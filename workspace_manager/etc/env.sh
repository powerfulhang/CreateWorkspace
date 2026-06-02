#!/bin/sh
# env.sh — shell-readable runtime overrides for bin/wm and bin/wm.csh
# Sourced by the wm launcher BEFORE exec'ing Python.
# Override PYTHON3 when the PATH python3 is not the system Python
# (e.g., when Calibre EDA environment is active).
PYTHON3=/usr/bin/python3
