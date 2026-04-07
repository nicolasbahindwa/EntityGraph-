#!/usr/bin/env python3
"""
DocuBase Graph Builder — Inspired by Graphify
==============================================
Builds a persistent, queryable knowledge graph from processed wiki documents.

Features from Graphify:
  - NetworkX-based graph with nodes (entities) and edges (relationships)
  - Confidence classification: EXTRACTED | INFERRED | AMBIGUOUS
  - SHA256-based incremental updates (only reprocess changed content)
  - Community detection (Louvain algorithm) for automatic clustering
  - "God nodes" identification (high-degree concept hubs)
  - Persistent graph.json for instant queries (no wiki re-reading)
  - Interactive HTML visualization (vis.js)

Note: Using Louvain algorithm instead of Leiden for Python 3.13 compatibility.

Usage:
    python graph_builder.py                  # build from all wiki/*.md
    python graph_builder.py --incremental    # only update changed documents
    python graph_builder.py --visualize      # generate HTML graph viewer
"""

import json
import hashlib
import logging
from pathlib import Path
from datetime import datetime
from typing import Optional
import re

# Graph processing
try:
    import networkx as nx
    import community as community_louvain  # python-louvain
    HAS_GRAPH_LIBS = True
except ImportError:
    HAS_GRAPH_LIBS = False
    print("⚠ Warning: networkx or python-louvain not installed.")
    print("  Install with: pip install networkx python-louvain")

BASE_DIR    = Path(__file__).parent
WIKI_DIR    = BASE_DIR / "wiki"
GRAPH_DIR   = BASE_DIR / "graph"
CACHE_DIR   = GRAPH_DIR / "cache"
GRAPH_FILE  = GRAPH_DIR / "graph.json"
HTML_FILE   = GRAPH_DIR / "index.html"

GRAPH_DIR.mkdir(parents=True, exist_ok=True)
CACHE_DIR.mkdir(parents=True, exist_ok=True)

logger = logging.getLogger("graph_builder")
logger.setLevel(logging.INFO)
if not logger.handlers:
    ch = logging.StreamHandler()
    ch.setFormatter(logging.Formatter("%(levelname)s  %(message)s"))
    logger.addHandler(ch)


# ── SHA256 Cache for Incremental Processing ──────────────────────────────────

def compute_file_hash(path: Path) -> str:
    """Compute SHA256 hash of file content."""
    sha = hashlib.sha256()
    sha.update(path.read_bytes())
    return sha.hexdigest()


def load_hash_cache() -> dict:
    """Load cached file hashes. Returns {filename: sha256}."""
    cache_file = CACHE_DIR / "hashes.json"
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))
    return {}


def save_hash_cache(cache: dict):
    """Persist hash cache."""
    cache_file = CACHE_DIR / "hashes.json"
    cache_file.write_text(json.dumps(cache, indent=2), encoding="utf-8")


def needs_update(wiki_file: Path, hash_cache: dict) -> bool:
    """Check if file content has changed since last processing."""
    current_hash = compute_file_hash(wiki_file)
    cached_hash = hash_cache.get(wiki_file.name)
    return current_hash != cached_hash


# ── Entity & Relationship Extraction from Wiki ───────────────────────────────

def extract_entities_from_wiki(wiki_file: Path) -> list[dict]:
    """
    Parse wiki file and extract entities from ## Key Entities section.
    Returns list of: {"name": str, "type": str, "description": str, "source": str}
    """
    content = wiki_file.read_text(encoding="utf-8")
    entities = []

    # Look for ## Key Entities section
    match = re.search(r"## Key Entities\s*\n(.*?)(?:\n##|\Z)", content, re.DOTALL)
    if not match:
        return entities

    section = match.group(1)
    # Parse lines like: - **Entity Name** (type): description
    pattern = r"- \*\*([^*]+)\*\*\s*\(([^)]+)\):\s*(.+)"
    for line in section.splitlines():
        m = re.match(pattern, line.strip())
        if m:
            entities.append({
                "name": m.group(1).strip(),
                "type": m.group(2).strip(),
                "description": m.group(3).strip(),
                "source": wiki_file.stem
            })

    return entities


def extract_relations_from_wiki(wiki_file: Path) -> list[dict]:
    """
    Parse wiki file and extract relations from ## Entity Relations section.
    Returns list of: {"from": str, "relation": str, "to": str, "source": str}
    """
    content = wiki_file.read_text(encoding="utf-8")
    relations = []

    # Look for ## Entity Relations section
    match = re.search(r"## Entity Relations\s*\n(.*?)(?:\n##|\Z)", content, re.DOTALL)
    if not match:
        return relations

    section = match.group(1)
    # Parse lines like: - [[EntityA]] → _relation_ → [[EntityB]]
    pattern = r"- \[\[([^\]]+)\]\]\s*→\s*_([^_]+)_\s*→\s*\[\[([^\]]+)\]\]"
    for line in section.splitlines():
        m = re.match(pattern, line.strip())
        if m:
            relations.append({
                "from": m.group(1).strip(),
                "relation": m.group(2).strip(),
                "to": m.group(3).strip(),
                "source": wiki_file.stem
            })

    return relations


# ── Graph Construction with Confidence Scoring ───────────────────────────────

def classify_relationship_confidence(relation: dict, entity_descriptions: dict) -> tuple[str, float]:
    """
    Classify a relationship as EXTRACTED, INFERRED, or AMBIGUOUS with confidence.

    Heuristic rules (in production, query LLM with evidence):
    - EXTRACTED (0.85-1.0): relation verb is concrete (e.g., "published", "founded", "invented")
    - INFERRED (0.6-0.84): relation is analytical (e.g., "influences", "relates to")
    - AMBIGUOUS (0.0-0.59): relation is vague (e.g., "connected to", "associated with")
    """
    relation_verb = relation["relation"].lower()

    # Concrete action verbs → EXTRACTED
    extracted_verbs = {"published", "wrote", "founded", "invented", "discovered",
                       "developed", "created", "designed", "proposed", "proven"}
    if any(v in relation_verb for v in extracted_verbs):
        return "EXTRACTED", 0.90

    # Analytical verbs → INFERRED
    inferred_verbs = {"influences", "extends", "uses", "implements", "based on",
                      "derived from", "builds upon", "inspired by"}
    if any(v in relation_verb for v in inferred_verbs):
        return "INFERRED", 0.75

    # Vague connection → AMBIGUOUS
    return "AMBIGUOUS", 0.50


def build_graph(wiki_files: list[Path], incremental: bool = False) -> nx.DiGraph:
    """
    Build NetworkX directed graph from wiki files.

    Nodes: entities with {name, type, description, sources: [doc_slug, ...]}
    Edges: relationships with {relation, classification, confidence, sources: [...]}
    """
    if not HAS_GRAPH_LIBS:
        logger.error("NetworkX not available. Cannot build graph.")
        return None

    G = nx.DiGraph()
    hash_cache = load_hash_cache() if incremental else {}
    updated_hashes = {}

    entity_descriptions = {}  # Global lookup: entity_name → description

    for wiki_file in wiki_files:
        if wiki_file.name in ("INDEX.md", "ENTITIES.md"):
            continue

        # Incremental check
        if incremental and not needs_update(wiki_file, hash_cache):
            logger.debug(f"  Skipping {wiki_file.name} (unchanged)")
            updated_hashes[wiki_file.name] = hash_cache[wiki_file.name]
            continue

        logger.info(f"  Processing {wiki_file.name}")

        # Extract entities
        entities = extract_entities_from_wiki(wiki_file)
        for ent in entities:
            name = ent["name"]
            if G.has_node(name):
                # Merge sources
                G.nodes[name]["sources"].append(ent["source"])
            else:
                G.add_node(name,
                           type=ent["type"],
                           description=ent["description"],
                           sources=[ent["source"]])
            entity_descriptions[name] = ent["description"]

        # Extract relations
        relations = extract_relations_from_wiki(wiki_file)
        for rel in relations:
            from_node = rel["from"]
            to_node = rel["to"]

            # Ensure nodes exist (sometimes relations reference entities not in Key Entities)
            if not G.has_node(from_node):
                G.add_node(from_node, type="unknown", description="", sources=[rel["source"]])
            if not G.has_node(to_node):
                G.add_node(to_node, type="unknown", description="", sources=[rel["source"]])

            classification, confidence = classify_relationship_confidence(rel, entity_descriptions)

            if G.has_edge(from_node, to_node):
                # Merge sources, update confidence if higher
                G.edges[from_node, to_node]["sources"].append(rel["source"])
                if confidence > G.edges[from_node, to_node]["confidence"]:
                    G.edges[from_node, to_node]["confidence"] = confidence
                    G.edges[from_node, to_node]["classification"] = classification
            else:
                G.add_edge(from_node, to_node,
                           relation=rel["relation"],
                           classification=classification,
                           confidence=confidence,
                           sources=[rel["source"]])

        # Update hash cache
        updated_hashes[wiki_file.name] = compute_file_hash(wiki_file)

    if incremental:
        save_hash_cache(updated_hashes)

    logger.info(f"  Graph built: {G.number_of_nodes()} nodes, {G.number_of_edges()} edges")
    return G


# ── Community Detection (Louvain Algorithm) ──────────────────────────────────

def detect_communities(G: nx.DiGraph) -> dict:
    """
    Apply Louvain algorithm for community detection.
    Returns {node_name: community_id}

    Note: Using Louvain instead of Leiden due to Python 3.13 compatibility.
    Louvain is similar to Leiden and works well for community detection.
    """
    if not HAS_GRAPH_LIBS:
        return {}

    # Convert to undirected for community detection
    G_undirected = G.to_undirected()

    try:
        # Louvain algorithm returns {node: community_id}
        communities = community_louvain.best_partition(G_undirected)
        logger.info(f"  Detected {len(set(communities.values()))} communities")
        return communities
    except Exception as e:
        logger.warning(f"  Community detection failed: {e}")
        return {}


# ── God Nodes Identification ──────────────────────────────────────────────────

def identify_god_nodes(G: nx.DiGraph, top_n: int = 10) -> list[tuple]:
    """
    Find highest-degree nodes (concept hubs).
    Returns [(node_name, degree), ...]
    """
    degrees = dict(G.degree())
    sorted_nodes = sorted(degrees.items(), key=lambda x: x[1], reverse=True)
    return sorted_nodes[:top_n]


# ── Graph Persistence (JSON) ──────────────────────────────────────────────────

def save_graph(G: nx.DiGraph, communities: dict, god_nodes: list):
    """Export graph to JSON for querying without re-reading wikis."""
    nodes = []
    for node in G.nodes():
        nodes.append({
            "id": node,
            "type": G.nodes[node].get("type", "unknown"),
            "description": G.nodes[node].get("description", ""),
            "sources": G.nodes[node].get("sources", []),
            "community": communities.get(node, 0),
            "degree": G.degree(node)
        })

    edges = []
    for from_node, to_node in G.edges():
        edges.append({
            "from": from_node,
            "to": to_node,
            "relation": G.edges[from_node, to_node].get("relation", ""),
            "classification": G.edges[from_node, to_node].get("classification", "INFERRED"),
            "confidence": G.edges[from_node, to_node].get("confidence", 0.5),
            "sources": G.edges[from_node, to_node].get("sources", [])
        })

    data = {
        "metadata": {
            "generated": datetime.now().isoformat(),
            "node_count": G.number_of_nodes(),
            "edge_count": G.number_of_edges(),
            "community_count": len(set(communities.values())) if communities else 0
        },
        "god_nodes": [{"name": name, "degree": deg} for name, deg in god_nodes],
        "nodes": nodes,
        "edges": edges
    }

    GRAPH_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info(f"  Graph saved: {GRAPH_FILE}")


# ── HTML Visualization (vis.js) ───────────────────────────────────────────────

def generate_html_viz(G: nx.DiGraph, communities: dict):
    """Generate interactive HTML graph using vis.js."""
    html_template = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>DocuBase Knowledge Graph</title>
  <script type="text/javascript" src="https://unpkg.com/vis-network/standalone/umd/vis-network.min.js"></script>
  <style>
    body { font-family: sans-serif; margin: 0; }
    #graph { width: 100%; height: 100vh; border: 1px solid #ccc; }
    #info { position: absolute; top: 10px; left: 10px; background: white;
            padding: 10px; border-radius: 5px; box-shadow: 0 2px 8px rgba(0,0,0,0.2);
            max-width: 300px; font-size: 14px; }
  </style>
</head>
<body>
  <div id="info">
    <h3>DocuBase Knowledge Graph</h3>
    <p><strong>Nodes:</strong> {{ node_count }}<br>
    <strong>Edges:</strong> {{ edge_count }}<br>
    <strong>Communities:</strong> {{ community_count }}</p>
    <p>Click a node to see details. Drag to explore.</p>
  </div>
  <div id="graph"></div>
  <script>
    const nodes = new vis.DataSet({{ nodes_json }});
    const edges = new vis.DataSet({{ edges_json }});
    const container = document.getElementById('graph');
    const data = { nodes: nodes, edges: edges };
    const options = {
      nodes: {
        shape: 'dot',
        size: 16,
        font: { size: 12 }
      },
      edges: {
        arrows: 'to',
        smooth: { type: 'continuous' }
      },
      physics: {
        stabilization: { iterations: 200 },
        barnesHut: { gravitationalConstant: -8000 }
      }
    };
    const network = new vis.Network(container, data, options);

    network.on("selectNode", function(params) {
      const nodeId = params.nodes[0];
      const node = nodes.get(nodeId);
      const infoDiv = document.getElementById('info');
      infoDiv.innerHTML = `
        <h3>${node.label}</h3>
        <p><strong>Type:</strong> ${node.type}<br>
        <strong>Community:</strong> ${node.group}<br>
        <strong>Degree:</strong> ${node.value}<br>
        <strong>Sources:</strong> ${node.sources.join(', ')}</p>
        <p>${node.title || ''}</p>
      `;
    });
  </script>
</body>
</html>"""

    # Prepare vis.js node data
    vis_nodes = []
    community_colors = {}
    for node in G.nodes():
        comm = communities.get(node, 0)
        if comm not in community_colors:
            # Generate color per community
            community_colors[comm] = f"hsl({(comm * 137) % 360}, 70%, 60%)"

        vis_nodes.append({
            "id": node,
            "label": node,
            "title": G.nodes[node].get("description", ""),
            "type": G.nodes[node].get("type", "unknown"),
            "group": comm,
            "color": community_colors[comm],
            "value": G.degree(node),  # Size by degree
            "sources": G.nodes[node].get("sources", [])
        })

    # Prepare vis.js edge data
    vis_edges = []
    for from_node, to_node in G.edges():
        classification = G.edges[from_node, to_node].get("classification", "INFERRED")
        confidence = G.edges[from_node, to_node].get("confidence", 0.5)

        # Edge styling by classification
        if classification == "EXTRACTED":
            color = "green"
            width = 2
        elif classification == "INFERRED":
            color = "blue"
            width = 1.5
        else:
            color = "gray"
            width = 1

        vis_edges.append({
            "from": from_node,
            "to": to_node,
            "title": f"{G.edges[from_node, to_node].get('relation', '')} ({classification} {confidence:.2f})",
            "color": color,
            "width": width
        })

    # Render template (simple string replacement)
    html = html_template.replace("{{ node_count }}", str(G.number_of_nodes()))
    html = html.replace("{{ edge_count }}", str(G.number_of_edges()))
    html = html.replace("{{ community_count }}", str(len(set(communities.values()))))
    html = html.replace("{{ nodes_json }}", json.dumps(vis_nodes))
    html = html.replace("{{ edges_json }}", json.dumps(vis_edges))

    HTML_FILE.write_text(html, encoding="utf-8")
    logger.info(f"  HTML visualization: {HTML_FILE}")


# ── Main Entry Point ──────────────────────────────────────────────────────────

def main(incremental: bool = False, visualize: bool = True):
    wiki_files = sorted(WIKI_DIR.glob("*.md"))
    if not wiki_files:
        logger.error("No wiki files found. Run pipeline.py first.")
        return

    logger.info(f"Building graph from {len(wiki_files)} wiki files…")
    G = build_graph(wiki_files, incremental=incremental)

    if G is None or G.number_of_nodes() == 0:
        logger.error("Graph construction failed or empty.")
        return

    # Community detection
    communities = detect_communities(G)

    # God nodes
    god_nodes = identify_god_nodes(G, top_n=10)
    logger.info("  Top god nodes:")
    for name, deg in god_nodes:
        logger.info(f"    {name}: {deg} connections")

    # Persist
    save_graph(G, communities, god_nodes)

    # Visualize
    if visualize:
        generate_html_viz(G, communities)

    logger.info("✓ Graph building complete!")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="DocuBase Graph Builder")
    parser.add_argument("--incremental", action="store_true",
                        help="Only update changed wiki files (SHA256 check)")
    parser.add_argument("--no-viz", action="store_true",
                        help="Skip HTML visualization generation")
    args = parser.parse_args()

    main(incremental=args.incremental, visualize=not args.no_viz)
