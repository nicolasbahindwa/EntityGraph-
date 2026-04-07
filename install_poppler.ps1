# DocuBase Poppler Installation Script for Windows
# This script downloads and installs poppler-utils automatically

Write-Host "DocuBase Poppler Installer" -ForegroundColor Cyan
Write-Host "=========================" -ForegroundColor Cyan
Write-Host ""

# Configuration
$POPPLER_VERSION = "24.08.0-0"
$POPPLER_URL = "https://github.com/oschwartz10612/poppler-windows/releases/download/v$POPPLER_VERSION/Release-$POPPLER_VERSION.zip"
$INSTALL_DIR = "C:\Program Files\poppler"
$TEMP_ZIP = "$env:TEMP\poppler.zip"

# Check if already installed
if (Test-Path "$INSTALL_DIR\Library\bin\pdfinfo.exe") {
    Write-Host "Poppler is already installed at: $INSTALL_DIR" -ForegroundColor Green
    Write-Host "Testing installation..." -ForegroundColor Yellow
    & "$INSTALL_DIR\Library\bin\pdfinfo.exe" -v
    Write-Host ""
    Write-Host "If you want to reinstall, delete: $INSTALL_DIR" -ForegroundColor Cyan
    exit 0
}

# Check for admin privileges
$isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

if (-not $isAdmin) {
    Write-Host "ERROR: This script requires Administrator privileges." -ForegroundColor Red
    Write-Host ""
    Write-Host "Please run PowerShell as Administrator:" -ForegroundColor Yellow
    Write-Host "  1. Right-click on PowerShell" -ForegroundColor White
    Write-Host "  2. Select 'Run as Administrator'" -ForegroundColor White
    Write-Host "  3. Navigate to: $PSScriptRoot" -ForegroundColor White
    Write-Host "  4. Run: .\install_poppler.ps1" -ForegroundColor White
    Write-Host ""
    Read-Host "Press Enter to exit"
    exit 1
}

Write-Host "Step 1: Downloading Poppler $POPPLER_VERSION..." -ForegroundColor Yellow
Write-Host "From: $POPPLER_URL" -ForegroundColor Gray
Write-Host ""

try {
    # Download with progress
    $ProgressPreference = 'SilentlyContinue'
    Invoke-WebRequest -Uri $POPPLER_URL -OutFile $TEMP_ZIP -UseBasicParsing
    Write-Host "Download complete!" -ForegroundColor Green
    Write-Host ""
} catch {
    Write-Host "ERROR: Failed to download poppler" -ForegroundColor Red
    Write-Host $_.Exception.Message -ForegroundColor Red
    Write-Host ""
    Write-Host "Manual download:" -ForegroundColor Yellow
    Write-Host "  1. Go to: https://github.com/oschwartz10612/poppler-windows/releases" -ForegroundColor White
    Write-Host "  2. Download: Release-$POPPLER_VERSION.zip" -ForegroundColor White
    Write-Host "  3. Extract to: $INSTALL_DIR" -ForegroundColor White
    Read-Host "Press Enter to exit"
    exit 1
}

Write-Host "Step 2: Extracting to $INSTALL_DIR..." -ForegroundColor Yellow

try {
    # Create directory if doesn't exist
    if (-not (Test-Path $INSTALL_DIR)) {
        New-Item -ItemType Directory -Path $INSTALL_DIR -Force | Out-Null
    }

    # Extract
    Expand-Archive -Path $TEMP_ZIP -DestinationPath $INSTALL_DIR -Force

    # Move files from Release-X.X.X-X subfolder to root if needed
    $extractedFolder = Get-ChildItem -Path $INSTALL_DIR -Directory | Where-Object { $_.Name -like "poppler-*" } | Select-Object -First 1
    if ($extractedFolder) {
        Get-ChildItem -Path $extractedFolder.FullName | Move-Item -Destination $INSTALL_DIR -Force
        Remove-Item -Path $extractedFolder.FullName -Recurse -Force
    }

    Write-Host "Extraction complete!" -ForegroundColor Green
    Write-Host ""
} catch {
    Write-Host "ERROR: Failed to extract poppler" -ForegroundColor Red
    Write-Host $_.Exception.Message -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

Write-Host "Step 3: Adding to System PATH..." -ForegroundColor Yellow

$binPath = "$INSTALL_DIR\Library\bin"

# Check if path exists
if (-not (Test-Path $binPath)) {
    Write-Host "WARNING: Expected bin folder not found at: $binPath" -ForegroundColor Red
    Write-Host "Checking for alternative structure..." -ForegroundColor Yellow

    # Try to find pdfinfo.exe
    $pdfinfo = Get-ChildItem -Path $INSTALL_DIR -Recurse -Filter "pdfinfo.exe" | Select-Object -First 1
    if ($pdfinfo) {
        $binPath = $pdfinfo.DirectoryName
        Write-Host "Found pdfinfo.exe at: $binPath" -ForegroundColor Green
    } else {
        Write-Host "ERROR: Could not find pdfinfo.exe" -ForegroundColor Red
        Write-Host "Manual setup required." -ForegroundColor Yellow
        Read-Host "Press Enter to exit"
        exit 1
    }
}

# Get current PATH
$currentPath = [Environment]::GetEnvironmentVariable("Path", "Machine")

# Check if already in PATH
if ($currentPath -like "*$binPath*") {
    Write-Host "PATH already contains poppler bin directory" -ForegroundColor Green
} else {
    try {
        # Add to PATH
        $newPath = "$currentPath;$binPath"
        [Environment]::SetEnvironmentVariable("Path", $newPath, "Machine")
        Write-Host "Added to System PATH: $binPath" -ForegroundColor Green
        Write-Host ""
        Write-Host "IMPORTANT: Restart your terminal for PATH changes to take effect!" -ForegroundColor Yellow
    } catch {
        Write-Host "ERROR: Failed to update PATH" -ForegroundColor Red
        Write-Host $_.Exception.Message -ForegroundColor Red
        Write-Host ""
        Write-Host "Manual PATH setup:" -ForegroundColor Yellow
        Write-Host "  1. Open System Properties > Environment Variables" -ForegroundColor White
        Write-Host "  2. Edit 'Path' under System Variables" -ForegroundColor White
        Write-Host "  3. Add: $binPath" -ForegroundColor White
    }
}

# Clean up
Write-Host ""
Write-Host "Step 4: Cleaning up..." -ForegroundColor Yellow
Remove-Item -Path $TEMP_ZIP -Force -ErrorAction SilentlyContinue
Write-Host "Done!" -ForegroundColor Green

Write-Host ""
Write-Host "============================================" -ForegroundColor Cyan
Write-Host "Installation Complete!" -ForegroundColor Green
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "Poppler installed to: $INSTALL_DIR" -ForegroundColor White
Write-Host "Executables at: $binPath" -ForegroundColor White
Write-Host ""
Write-Host "Next steps:" -ForegroundColor Yellow
Write-Host "  1. RESTART your PowerShell/terminal (for PATH to update)" -ForegroundColor White
Write-Host "  2. Test: pdfinfo -v" -ForegroundColor White
Write-Host "  3. Run: python pipeline.py raw/your-document.pdf" -ForegroundColor White
Write-Host ""

Read-Host "Press Enter to exit"
