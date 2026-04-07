#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Quick test script to validate DocuBase concept with Ollama.
Tests: model connectivity, basic text extraction, summarization.
"""

import json
import requests
import sys
from pathlib import Path

# Fix Windows console encoding
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding='utf-8')

# Configuration
OLLAMA_BASE_URL = "http://localhost:11434"
MODEL = "llama3.1:latest"  # Change to test other models

def test_ollama_connection():
    """Verify Ollama is running and model is available."""
    try:
        response = requests.get(f"{OLLAMA_BASE_URL}/api/tags")
        models = response.json().get("models", [])
        available = [m["name"] for m in models]
        print(f"✓ Ollama running. Available models: {available}")

        if MODEL not in available:
            print(f"⚠ Warning: {MODEL} not in available models")
            return False
        return True
    except Exception as e:
        print(f"✗ Ollama connection failed: {e}")
        return False

def call_ollama(prompt, system_prompt=None):
    """Send a prompt to Ollama and get response."""
    payload = {
        "model": MODEL,
        "prompt": prompt,
        "stream": False
    }
    if system_prompt:
        payload["system"] = system_prompt

    try:
        response = requests.post(
            f"{OLLAMA_BASE_URL}/api/generate",
            json=payload,
            timeout=120
        )
        response.raise_for_status()
        return response.json()["response"]
    except Exception as e:
        print(f"✗ Ollama call failed: {e}")
        return None

def test_page_summarization():
    """Test summarizing a page of text."""
    sample_text = """
    Machine learning is a subset of artificial intelligence that focuses on
    the development of algorithms that can learn from and make predictions
    based on data. Unlike traditional programming, where explicit instructions
    are provided, machine learning models identify patterns in data to make
    decisions with minimal human intervention.

    There are three main types: supervised learning (labeled data),
    unsupervised learning (unlabeled data), and reinforcement learning
    (reward-based). Common applications include image recognition, natural
    language processing, and recommendation systems.
    """

    system_prompt = """You are a document processing assistant. Summarize the
    given text into 2-3 concise sentences, preserving key concepts and facts."""

    print("\n--- Testing Page Summarization ---")
    print(f"Input length: {len(sample_text)} chars")

    summary = call_ollama(sample_text, system_prompt)
    if summary:
        print(f"✓ Summary generated ({len(summary)} chars):")
        print(f"  {summary.strip()}")
        return True
    return False

def test_entity_extraction():
    """Test extracting entities and relationships."""
    sample_text = """
    Albert Einstein published his theory of special relativity in 1905 while
    working at the Swiss Patent Office in Bern. His famous equation E=mc²
    established the relationship between mass and energy. Later, he developed
    the general theory of relativity at the University of Berlin.
    """

    prompt = f"""Extract entities from this text in JSON format:
    {{
      "people": [...],
      "organizations": [...],
      "locations": [...],
      "concepts": [...]
    }}

    Text: {sample_text}

    Respond ONLY with valid JSON, no other text."""

    print("\n--- Testing Entity Extraction ---")
    result = call_ollama(prompt)

    if result:
        try:
            # Try to parse JSON
            entities = json.loads(result.strip())
            print(f"✓ Entities extracted:")
            print(f"  {json.dumps(entities, indent=2)}")
            return True
        except json.JSONDecodeError:
            print(f"⚠ Response not valid JSON:")
            print(f"  {result[:200]}...")
            return False
    return False

def test_performance():
    """Quick performance test with timing."""
    import time

    print("\n--- Testing Performance ---")
    prompt = "Explain what a binary search tree is in one sentence."

    start = time.time()
    response = call_ollama(prompt)
    elapsed = time.time() - start

    if response:
        print(f"✓ Response time: {elapsed:.2f}s")
        print(f"  Tokens/sec: ~{len(response.split()) / elapsed:.1f} words/sec")
        return True
    return False

def main():
    print(f"DocuBase Ollama Test Suite")
    print(f"Model: {MODEL}\n")

    results = []

    # Run tests
    results.append(("Connection", test_ollama_connection()))
    results.append(("Summarization", test_page_summarization()))
    results.append(("Entity Extraction", test_entity_extraction()))
    results.append(("Performance", test_performance()))

    # Summary
    print("\n" + "="*50)
    print("RESULTS:")
    for test_name, passed in results:
        status = "✓ PASS" if passed else "✗ FAIL"
        print(f"  {status} - {test_name}")

    passed = sum(1 for _, p in results if p)
    print(f"\n{passed}/{len(results)} tests passed")

    if passed == len(results):
        print("\n✓ Ollama is ready for DocuBase processing!")
    else:
        print("\n⚠ Fix failing tests before proceeding")

if __name__ == "__main__":
    main()
