# ORB-Pullback

Механическая внутридневная стратегия ORB-Pullback: бэктест, дашборд Streamlit и paper-торговля на Yahoo Finance (задержка ~10 мин). Реальные ордера брокеру не отправляются.

Спецификация: `orb_pullback_agent_prompt.md`.

## Требования

- Docker и Docker Compose
- Локальный Python не нужен

## Запуск

- Runtime (`data`, `state`, `reports`) — **named volumes** `orb_data` / `orb_state` / `orb_reports`
- Код и конфиг (`src`, `config`, `scripts`, `tests`, `.streamlit`) — **в образе** при `docker compose build`

После правки `config.yaml` или кода нужен rebuild образа (`make apply` или `docker compose up -d --build`).

```bash
# первый раз: перенести уже накопленные данные с хоста в volumes
make volumes-migrate

docker compose build
docker compose up -d
```

Дашборд: http://127.0.0.1:8501

Сервисы: `dashboard` (UI) и `live` (paper на MNQ).

Экспорт lock/review pack на хост (для git): `make volumes-sync`.

Вкладка **Params**: draft в `state/runtime_config.yaml` (volume).  
**Explore on history data** — прогон draft на истории в отдельные отчёты `*_history_explore`; официальная History и lock не меняются.  
**Lock & reset forward** — фиксация значений с экрана (сначала показывается diff draft ↔ locked) + void forward. Live всегда на locked.

## Тесты

```bash
docker compose run --rm dashboard pytest -q
```

Три критических теста (§8): lookahead, signals, execution.

## Данные

```bash
docker compose run --rm dashboard python scripts/accumulate_data.py
```

Накопление 5m/1m MNQ и MES в volume `orb_data` (`/app/data/candles/`).

## Бэктест (история — только проверка кода)

```bash
docker compose run --rm dashboard python -m orb_pullback.backtest
```

Пишет журналы в `reports/`, аннотации дней, воронку, `manual_review_pack.json`.

## Фиксация правил (§9.2)

После приёмки прототипа (одноразово):

```bash
docker compose run --rm dashboard python scripts/lock_rules.py --from-factory
```

Создаёт `state/rules_lock.json` и печатает команду для git-тега `rules-lock-<config_hash>`. Дальше — только forward.

- `--from-factory` — `config.yaml` из образа → `state/locked_config.yaml`; Explore draft сбрасывается.
- без флага (или `--keep-ui-lock`) — переписать `rules_lock.json` для уже имеющегося `locked_config.yaml` (если его нет — берётся из образа).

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

**После изменения конфига нужен relock.** Одного rebuild недостаточно: `state/locked_config.yaml` (volume) имеет приоритет над `config.yaml` из образа, поэтому Live/Forward продолжат работать по старым правилам, пока не выполнен `lock_rules.py --from-factory` (это делает `apply_config.sh`).

После изменения конфига или календаря:

```bash
# убрать кэши / мусорные папки (reports;C и т.п.)
make clean

# полная пересборка: image rebuild + pytest + backtest + commit + push
make apply

# то же вручную
./scripts/apply_config.sh --test --commit --push

# без бэктеста (rebuild + lock + up)
./scripts/apply_config.sh --no-backtest
```

Флаги скрипта: `--commit`, `--push`, `--test`, `--no-backtest`, `--help` (rebuild всегда). `--commit`/`--push` отказываются работать, если в `src/`, `tests/`, `scripts/` есть unstaged или untracked файлы.

Смена hash обнуляет forward-выборку (§9.2). Так же действует изменение или удаление строк календаря с датой не позже даты lock; добавление будущих дат выборку не обнуляет. Digests на вкладке Params должны совпасть с `state/rules_lock.json`.
