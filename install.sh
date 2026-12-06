#!/data/data/com.termux/files/usr/bin/bash
# Usage: ./install.sh
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
pkg update -y
pkg install -y python llama-cpp curl
mkdir -p "$HOME/models"
chmod +x "$DIR/kai.py"
ln -sf "$DIR/kai.py" "$PREFIX/bin/kai"
echo
echo "Installed. Run: kai"
echo "(it will ask you for a Hugging Face model on first run)"
