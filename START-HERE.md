# Start here

1. Put this folder where you keep code. On Windows, put it inside WSL2 (Ubuntu), not under `C:\`.
2. Install Git, Docker Desktop, `uv`, `make`, Claude Code and Codex.
3. In this folder:

       git init -b main
       git add -A
       git commit -m "Starter kit: rules, design, tested baseline"
       bash scripts/db_check.sh

   The last line must be `TOTAL checks=162 failed=0`. If not, stop and fix that first.
4. Create a **private** GitHub repository and push.
5. Open Claude Code here and type:

       Read prompts/build.md and do prompts/01-repo-skeleton-and-quality-gate.md. Plan first and wait for my approval.

The full guide, with models and the review loop, is in the playbook: https://claude.ai/artifact/WauPP4cH5fzyQef99bRGnm
