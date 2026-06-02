#!/usr/bin/env tcsh

# wm.csh — IC Workspace Manager launcher (tcsh)
# Version: V1.1
#   V1.1 — Delegate to bin/wm (bash) so the flock-based single-instance guard,
#          env.sh sourcing, and PYTHON3 resolution have a single source of truth.

set wm_bin = `dirname $0:a`
exec "$wm_bin/wm" $argv:q
