#!/usr/bin/env bash
repo=$(git rev-parse --show-toplevel)
cd "$repo" || exit 1
prek try-repo "$repo" check-archived-hooks --verbose --all-files --stage manual
