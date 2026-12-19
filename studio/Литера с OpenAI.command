#!/bin/bash
cd "$(dirname "$0")" || exit 1
exec ./Старт.command --api --port 18774
