<p align="center">
  <img width="100%" src="screenshots/banner.svg" alt="Shiori — Личный дневник аниме и рекомендации" />
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3" />
  <img src="https://img.shields.io/badge/REST%20API-1f6feb?style=flat-square" alt="REST API" />
  <img src="https://img.shields.io/badge/AniList-GraphQL-E10098?style=flat-square&logo=graphql&logoColor=white" alt="AniList GraphQL" />
  <img src="https://img.shields.io/badge/Docker-ready-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker" />
  <img src="https://img.shields.io/badge/tests-3%2F3%20passing-2ea043?style=flat-square" alt="unittest 3/3" />
</p>

<p align="center">
  <a href="#запуск-и-проверка">Запуск и проверка</a> &nbsp;·&nbsp;
  <a href="#как-работает">Как работает</a> &nbsp;·&nbsp;
  <a href="#где-смотреть-код">Где смотреть код</a> &nbsp;·&nbsp;
  <a href="#галерея">Галерея</a>
</p>

На какой серии я остановился? Что посмотреть после финала? **Shiori** хранит прогресс, оценки и короткие заметки, а из ещё не добавленных сериалов собирает подборку по любимым жанрам и студиям.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="screenshots/02_library_dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="screenshots/01_library_light.png" />
    <img src="screenshots/02_library_dark.png" width="96%" alt="Библиотека Shiori: текущая серия, профиль жанров и рекомендации" />
  </picture>
</p>

## Запуск и проверка

Сервер работает на стандартной библиотеке Python. Из корня проекта:

```bash
python app.py
```

В Windows можно запустить `py -3 app.py` или открыть `Запустить_Shiori.bat`. Вариант с Docker: `docker compose up --build`.

Откройте [127.0.0.1:8088](http://127.0.0.1:8088). В библиотеке уже есть 12 сериалов, в каталоге — 19. Нажмите **+1** у «Фрирен»: счётчик сменится с 22 на 23 из 28. Обновите страницу — прогресс сохранится. Для этого сценария интернет не нужен.

## Как работает

Что происходит после нажатия «+1»:

1. [Обработчик API](shiori/api.py) получает `POST /api/v1/library/154587/progress`. На последней серии он меняет статус на «Просмотрено».
2. [Хранилище](shiori/nosql.py) обновляет документ и вторичные индексы. Новая версия коллекции записывается во временный файл, который затем заменяет прежний JSON.
3. Сервер сбрасывает кеш аналитики и рекомендаций. Следующий запрос к [аналитике](http://127.0.0.1:8088/api/v1/analytics) пересчитает результат. Повторный запрос вернёт его из памяти с заголовком `X-Cache: HIT`.

В кеше помещается 256 ключей. Для поиска данные хранятся пять минут, для аналитики и рекомендаций — десять. Когда места не хватает, вытесняется ключ, к которому дольше всего не обращались. [Статистика кеша](http://127.0.0.1:8088/api/v1/nosql/stats) доступна на запущенном сервере.

## Где смотреть код

- [Алгоритм рекомендаций](shiori/recommender.py#L51) исключает сериалы из библиотеки, взвешивает жанры по выставленным оценкам, учитывает рейтинг AniList и добавляет бонус за знакомую студию. Карточка объясняет, какие жанры совпали. Процент совпадения — балл для сортировки, а не вероятность того, что сериал понравится.
- [Поиск через AniList](shiori/anilist.py) обращается к внешнему каталогу по GraphQL. Если запрос не проходит, сервер ищет по названиям в локальном каталоге.
- [Документное хранилище и кеш](shiori/nosql.py#L240) — вторичные индексы, атомарная перезапись JSON и TTL/LRU-кеш без внешней СУБД.

## Галерея

<details>
<summary>Показать светлую тему, каталог и мобильный вид</summary>
<br />

**Светлая тема**

<img src="screenshots/01_library_light.png" width="100%" alt="Библиотека Shiori — светлая тема" />

**Каталог тайтлов**

<img src="screenshots/03_catalog.png" width="100%" alt="Каталог Shiori" />

**Мобильный вид**

<p align="center">
  <img src="screenshots/04_mobile.png" width="380" alt="Мобильная версия Shiori" />
</p>

</details>

## Проверка и ограничения

```bash
python -m unittest discover -s tests -v
```

[Тесты](tests/test_shiori.py) проверяют обновление индексов, чтение после перезапуска, истечение TTL, вытеснение по LRU и сброс кеша при изменении прогресса через HTTP. Запрос к AniList в тесте заменён локальной заглушкой.

Shiori рассчитан на одного пользователя и один процесс. Авторизации нет, а при каждом изменении коллекция целиком перезаписывается в [data/](data/). Для небольшой домашней библиотеки это позволяет обойтись без отдельной СУБД. Для общего сервиса понадобятся учётные записи и транзакционное хранилище.

---

Метаданные и иллюстрации: [AniList](https://anilist.co/). Шрифты: [Golos Text](static/fonts/OFL-golostext.txt) и [Shippori Mincho B1](static/fonts/OFL-shipporiminchob1.txt).

<p align="center">
  <a href="https://github.com/SlyqeN">← Все проекты в профиле @SlyqeN</a>
</p>
