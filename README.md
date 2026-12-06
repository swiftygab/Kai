# Kai

Offline AI assistant for Termux. Runs a local GGUF model with llama.cpp.
No API, no account. Works with or without internet (internet is only needed to download a model).

## Install

    pkg install git
    git clone https://github.com/YOUR_USER/kai
    cd kai
    ./install.sh

## First run

    kai

With no model installed, Kai asks for one: paste a Hugging Face repo
(like `bartowski/Qwen2.5-1.5B-Instruct-GGUF`) or a direct `.gguf` link, then pick a file
(Q4_K_M is a good default). It downloads to `~/models/` with a progress bar and resumes if interrupted.

Pick a size that fits your RAM: 1-1.5B for 4 GB, 3B for 6-8 GB.

## Use

    kai                    # chat
    kai "your question"    # one-shot
    ls -la | kai "explain" # pipe input
    kai --model            # switch or download another model

In chat: `/help` `/clear` `/model` `/exit`, and Ctrl+C stops a reply.

## Customize

- Edit `prompt.txt` to change Kai's behavior and tone.
- Gated models need a token: `export HF_TOKEN=hf_...`
- Env vars: `KAI_MODEL_PATH`, `KAI_MODELS_DIR`, `KAI_PORT`, `KAI_CTX`, `NO_COLOR`.
