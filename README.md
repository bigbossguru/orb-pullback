# ORB-Pullback

Механическая внутридневная стратегия ORB-Pullback: бэктест, дашборд Streamlit и paper-торговля на Yahoo Finance (задержка ~10 мин). Реальные ордера брокеру не отправляются.

Спецификация: `orb_pullback_agent_prompt.md`.

## Требования

- Docker и Docker Compose
- Локальный Python не нужен

## Запуск

```bash
docker compose build
docker compose up -d
```

Дашборд: http://127.0.0.1:8501

Сервисы: `dashboard` (UI) и `live` (paper на MNQ).

## Тесты

```bash
docker compose run --rm dashboard pytest -q
```

Три критических теста (§8): lookahead, signals, execution.

## Данные

```bash
docker compose run --rm dashboard python scripts/accumulate_data.py
```

Накопление 5m/1m MNQ и MES в `data/candles/`.

## Бэктест (история — только проверка кода)

```bash
docker compose run --rm dashboard python -m orb_pullback.backtest
```

Пишет журналы в `reports/`, аннотации дней, воронку, `manual_review_pack.json`.

## Фиксация правил (§9.2)

После приёмки прототипа (одноразово):

```bash
docker compose run --rm dashboard python scripts/lock_rules.py
```

Создаёт `state/rules_lock.json` и git-тег `rules-lock-<config_hash>`. Дальше — только forward.

## Paper / forward

```bash
docker compose up -d live
```

- Опрос ~1 мин, решения по закрытым 5m, исполнение по 1m
- После 16:20 ET: reload дня → сохранение → пересчёт тем же кодом = **официальная forward-выборка**
- Вкладка «Live paper» / «Forward» на дашборде

## Отчёт §9

```bash
docker compose run --rm dashboard python -m orb_pullback.report.verdict
```

Пока forward-сделок MNQ < 200: «Недостаточно данных».

## Конфигурация

Все параметры: `config/config.yaml`. Календарь: `config/calendar_events.csv`.

После изменения конфига или календаря:

```bash
# убрать кэши / мусорные папки (reports;C и т.п.)
make clean

# полная пересборка: Docker rebuild + pytest + backtest + commit + push
make apply

# то же вручную
./scripts/apply_config.sh --rebuild --test --commit --push

# без бэктеста (только lock + restart)
./scripts/apply_config.sh --no-backtest
```

Флаги скрипта: `--commit`, `--push`, `--test`, `--rebuild`, `--no-backtest`, `--help`.

Смена hash обнуляет forward-выборку (§9.2). Digests на вкладке Params должны совпасть с `state/rules_lock.json`.
