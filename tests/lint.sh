#!/usr/bin/env bash
# Lint with the versions in mise.toml: `mise install` once, then `mise x -- tests/lint.sh`.
set -euo pipefail
cd "$(dirname "$0")/.."
ruff check --isolated --no-cache --select E9,F scripts tests research
shellcheck --exclude SC1091 scripts/*.sh tests/*.sh # SC1091: local.env is written on the machine
shellcheck --severity warning research/ablation/*/*.sh # as they were linted in awl
actionlint
