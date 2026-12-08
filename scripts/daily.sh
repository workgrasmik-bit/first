#!/usr/bin/env bash
# Ежедневный прогон: план звонков на сегодня + XLSX.
# Запуск: ./scripts/daily.sh [ГГГГ-ММ-ДД]
set -euo pipefail
cd "$(dirname "$0")/.."

DATE="${1:-$(date +%F)}"

echo "== Прогон за $DATE =="
python3 -m lidogen.cli --store data/leads.json day --date "$DATE" --limit 20
python3 -m lidogen.cli --store data/leads.json stats --date "$DATE"
