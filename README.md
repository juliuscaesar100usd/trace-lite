<div align="center">
  <img src="assets/banner.svg" alt="TRACE Lite — Follow the money. Reveal the network. Protect the people." width="100%">
</div>

<h1 align="center">TRACE Lite</h1>

<p align="center"><b>Follow the money. Reveal the network. Protect the people.</b></p>

<p align="center">Интеллектуальная система анализа финансовых транзакций, обнаружения аномалий и исследования подозрительных денежных сетей с объяснимым риск-скорингом и AI-ассистентом расследований.</p>

<p align="center">Команда <b>Shubarkudyk</b> · Hackathon project TRACE Lite</p>

<p align="center">
  <img alt="Python 3.12.3" src="https://img.shields.io/badge/Python-3.12.3-3776AB?style=flat-square&amp;logo=python&amp;logoColor=white">
  <img alt="Streamlit" src="https://img.shields.io/badge/Streamlit-1.69-FF4B4B?style=flat-square&amp;logo=streamlit&amp;logoColor=white">
  <img alt="NetworkX" src="https://img.shields.io/badge/NetworkX-3.7-0f766e?style=flat-square">
  <img alt="Plotly" src="https://img.shields.io/badge/Plotly-7.3-3F4F75?style=flat-square&amp;logo=plotly&amp;logoColor=white">
  <img alt="102 passing tests" src="https://img.shields.io/badge/Tests-102%20passing-0f766e?style=flat-square">
  <img alt="15/15 submission validation" src="https://img.shields.io/badge/Validator-15%2F15-0f766e?style=flat-square">
  <img alt="Explainable AI" src="https://img.shields.io/badge/Explainable-AI-0b1f33?style=flat-square">
  <img alt="Hackathon project" src="https://img.shields.io/badge/Hackathon-Project-0b1f33?style=flat-square">
</p>

<p align="center">
  <a href="#headline-results">Результаты</a> ·
  <a href="#problem-solution">Задача и решение</a> ·
  <a href="#screenshots">Скриншоты</a> ·
  <a href="#capabilities">Возможности</a> ·
  <a href="#innovations">Что отличает</a> ·
  <a href="#case-pat-cir-002">Кейс PAT-CIR-002</a> ·
  <a href="#architecture">Архитектура</a> ·
  <a href="#scoring">Скоринг</a> ·
  <a href="#copilot">AI Copilot</a> ·
  <a href="#quick-start">Быстрый старт</a> ·
  <a href="#dataset-results">Данные и результаты</a> ·
  <a href="#verification">Проверка</a> ·
  <a href="#repository-structure">Структура</a> ·
  <a href="#ethics">Этика</a> ·
  <a href="#team">Команда</a> ·
  <a href="README_EN.md">English summary</a>
</p>

<a id="headline-results"></a>

## Ключевые результаты

Проверенные результаты на организаторском датасете [`transactions.csv`](transactions.csv) с конфигурацией по умолчанию:

| Показатель | Результат |
|---|---:|
| Проанализировано транзакций | 1 000 |
| Уникальных счетов | 205 |
| Общий объём переводов | 52 570 190 ₸ |
| Транзакций высокого риска | 42 |
| Счетов высокого риска | 12 |
| Потенциальных посредников | 29 |
| Обнаруженных паттернов | 31 |
| Типов паттернов | 7 |
| Графовых сообществ | 15 |

Распределение по уровням риска: **42 High / 66 Medium / 892 Low** для транзакций и **12 High / 30 Medium / 163 Low** для счетов. Обнаружено **116 уникальных транзакций**, участвующих в паттернах; **15** линейных цепочек; **15** структурных сообществ (Louvain, modularity `0.747734`, seed `42`, resolution `1.0`).

> **Важно:** это аналитические находки, а не подтверждённые случаи мошенничества. Организаторские ground-truth метки мошенничества не предоставлены участникам; точность, precision, recall и F1 не заявляются. Риск-баллы не являются вероятностями мошенничества, а паттерны — гипотезами для проверки человеком.

<a id="interface"></a>

## Главный экран

<p align="center">
  <img src="assets/screenshots/overview.png" alt="TRACE Lite — главный экран Investigation Overview с ключевыми метриками организаторского датасета" width="100%">
</p>
<p align="center"><sub><b>Investigation Overview.</b> Сводка по датасету, распределение риска, обнаруженные паттерны и быстрый переход к расследованию; загрузка CSV доступна в боковой панели.</sub></p>

<a id="problem-solution"></a>

## Задача и решение

Анализ отдельной транзакции часто недостаточен: мошенничество может проявляться не в одном платеже, а в **сети промежуточных счетов**, где важны время операций, согласованность сумм и направленные связи между участниками. TRACE Lite помогает финансовому аналитику увидеть эту картину целиком, объяснить причины риск-балла и перейти от сигнала к проверяемому делу.

Продукт построен вокруг рабочего процесса расследования:

**Обнаружение → Объяснение → Расследование → Анализ связей → Проверка → Отчёт**

| Этап | Что делает TRACE Lite |
|---|---|
| Обнаружение | Принимает CSV, проверяет схему и строки, рассчитывает 15 транзакционных и 15 счётовых индикаторов, находит 7 типов поведенческих и временных сетевых паттернов. |
| Объяснение | Формирует детерминированные баллы 0–100, показывает вклад каждого индикатора (raw и effective), evidence family и понятные причины. |
| Расследование | Открывает карточки транзакций и счетов, роли счетов, связанные паттерны, хронологические свидетельства и Investigation Copilot. |
| Анализ связей | Строит ориентированный граф счетов, исследует окрестности 1–2 hops, линейные цепочки, циклы, агрегацию, распределение и сообщества. |
| Проверка | Даёт человеку очередь проверки со статусами и заметками, а также копируемые/скачиваемые отчёты; статусы не меняют оценки. |
| Отчёт | Экспортирует аналитические CSV/PDF-отчёты и защищённый официальный `results.csv`; AI-черновик явно отделён от канонических доказательств. |

<a id="screenshots"></a>

## Скриншоты приложения

Все изображения ниже — подлинные скриншоты финального приложения TRACE Lite на организаторском датасете. Они оптимизированы без изменения интерфейса и не содержат API-ключей или персональных данных.

<table>
<tr>
<td width="50%" valign="top">
  <p align="center"><img src="assets/screenshots/transaction-risk.png" alt="Карточка транзакции T000619 с риск-баллом 100 и разложением вклада индикаторов" width="100%"></p>
  <p align="center"><sub><b>Транзакция и объяснение.</b> T000619: балл 100/100, причины, raw/effective-вклад индикаторов и связанный паттерн PAT-LIN-007.</sub></p>
</td>
<td width="50%" valign="top">
  <p align="center"><img src="assets/screenshots/account-investigation.png" alt="Карточка счета ACC0005 с ролями circular и intermediary" width="100%"></p>
  <p align="center"><sub><b>Исследование счёта.</b> ACC0005: 87/100 High, роли circular и intermediary, связи с PAT-CIR-002 и PAT-LIN-010.</sub></p>
</td>
</tr>
<tr>
<td width="50%" valign="top">
  <p align="center"><img src="assets/screenshots/linear-flow.png" alt="Визуализация линейного паттерна PAT-LIN-010 в Pattern Explorer" width="100%"></p>
  <p align="center"><sub><b>Линейная цепочка.</b> PAT-LIN-010: хронологические переходы, сила паттерна и раскрытие пересечений с другими паттернами.</sub></p>
</td>
<td width="50%" valign="top">
  <p align="center"><img src="assets/screenshots/circular-flow.png" alt="Визуализация циклического паттерна PAT-CIR-002 в Pattern Explorer" width="100%"></p>
  <p align="center"><sub><b>Денежный цикл.</b> PAT-CIR-002: направленный цикл из четырёх счетов, retention 97.1% и пересечение с PAT-LIN-010.</sub></p>
</td>
</tr>
<tr>
<td width="50%" valign="top">
  <p align="center"><img src="assets/screenshots/aggregation-flow.png" alt="Визуализация агрегации средств PAT-AGG-002 с FIFO-сопоставлением входящих переводов" width="100%"></p>
  <p align="center"><sub><b>Агрегация средств.</b> PAT-AGG-002: несколько входящих переводов сопоставлены с исходящим потоком; показаны покрытие и ограничения аллокационной гипотезы.</sub></p>
</td>
<td width="50%" valign="top">
  <p align="center"><img src="assets/screenshots/split-flow.png" alt="Визуализация распределения средств PAT-SPL-004 между несколькими получателями" width="100%"></p>
  <p align="center"><sub><b>Распределение средств.</b> PAT-SPL-004: один входящий поток распределяется между несколькими получателями; показаны доли, задержки и ограничения.</sub></p>
</td>
</tr>
<tr>
<td width="50%" valign="top">
  <p align="center"><img src="assets/screenshots/investigation-copilot.png" alt="Страница Investigation Copilot с каноническими доказательствами и статусом провайдера" width="100%"></p>
  <p align="center"><sub><b>Investigation Copilot.</b> Канонические доказательства, разложение вклада индикаторов и статус провайдера; без ключа доступен явно помеченный детерминированный offline-режим.</sub></p>
</td>
<td width="50%" valign="top">
  <p align="center"><img src="assets/screenshots/review-queue.png" alt="Очередь проверки аналитика с элементом T000619 и статусом To review" width="100%"></p>
  <p align="center"><sub><b>Очередь проверки.</b> Человеко-контролируемые статусы, заметки аналитика, ссылки на доказательства и экспорт отчётов по элементу.</sub></p>
</td>
</tr>
</table>

<a id="capabilities"></a>

## Основные возможности

### Загрузка и проверка данных

- CSV ingestion с ограничением размера файла 10 МБ; исходный файл не изменяется и не исполняется.
- Проверка обязательной схемы из 8 колонок, типов, идентификаторов, сумм и временных меток.
- Контролируемая обработка ошибок: некорректные строки отклоняются с причинами, предупреждения показываются отдельно.
- Статистика качества датасета: принятые/отклонённые строки, дубликаты, пропуски, каналы, временной профиль.
- Автоматическая загрузка [`transactions.csv`](transactions.csv) при наличии; загрузка совместимого CSV доступна в sidebar, демо-пример — [`data/sample_transactions.csv`](data/sample_transactions.csv).

### Поведенческая аналитика

- **15 транзакционных индикаторов**: отклонение суммы от базовой линии отправителя, ночная активность, быстрые исходящие, новый получатель, быстрое пересылание, сходство сумм при layering, coordinated fan-in, повторяющиеся переводы, round-amount structuring, скоординированные суммы, takeover-like burst и четыре временных сетевых индикатора.
- **15 счётовых индикаторов**: поведение посредника, ограниченная экспозиция к рискованным транзакциям, история отклонений сумм, серии активности, funneling, сетевая позиция, повторяющиеся/структурированные операции, паттерны агрегации, распределения, циклов и линейных цепочек.
- Все признаки рассчитываются детерминированно из входных данных и конфигурации; ground-truth метки не используются.

### Объяснимый риск-скоринг

- Детерминированные целочисленные оценки **0–100** отдельно для транзакций и счетов.
- Уровни риска: **Low 0–39**, **Medium 40–69**, **High 70–100**.
- Разложение вклада каждого индикатора: `weight`, `severity`, raw-вклад, effective-вклад, `evidence_family`, позиция в family и коэффициент затухания.
- Понятные человеку объяснения на основе шаблонов; топ-1–3 причины сортируются по effective-вкладу.
- Оценки воспроизводимы и не меняются при отображении, проверке или работе Copilot.

### Временной анализ денежных сетей

- Ориентированный граф с сохранением параллельных переводов и self-loops; для потоковых выводов self-transfers исключаются.
- **Bounded FIFO monetary matching**: входящие переводы строго раньше исходящих, в пределах 24 часов, без двойного учёта; результат — аллокационная гипотеза, а не доказательство происхождения средств.
- **7 типов паттернов**: линейные цепочки, денежные циклы (3–6 счетов), агрегация, распределение, повторяющиеся переводы, скоординированные суммы, аномальные серии исходящих переводов.
- Единая схема паттерна: счета, транзакции, направленные связи, временные метки, суммы, длительность, consistency, strength, роли, explanation, limitations и overlap.
- Интерактивные окрестности 1–2 hops, risk-colored subgraph, Pattern Explorer и хронологические timeline-представления.

### Investigation Copilot

- Использует **только** канонические evidence packets из read-only сервиса расследования.
- Поддерживает контекстные вопросы по транзакции, счёту или паттерну с ссылками на evidence references.
- Внешний LLM — опциональный, OpenAI-compatible/DeepSeek, включается только при явном согласии аналитика и только для проверенного организаторского синтетического датасета.
- Строгая валидация структуры ответа, ссылок на доказательства, идентификаторов, канонических оценок и запрещённых утверждений.
- Без API-ключа и интернета работает **детерминированный offline fallback** с явной меткой: `Evidence-based automated summary — no external AI service used.` Это не ответ LLM.

### Рабочее пространство аналитика

- Страницы Overview, Transaction Analysis, Account Investigation, Network Analysis, Investigation Copilot, Review Queue и Export.
- Фильтры, сортировка, поиск по ID, карточки сущностей, cross-links между транзакциями, счетами, паттернами и сообществами.
- Хронологическая таблица свидетельств с шагом времени и явным предупреждением, что порядок событий не доказывает причинность.
- Визуализация топологии для всех семи типов паттернов; каждое ребро соответствует реальной транзакции паттерна.

### Очередь проверки и отчёты

- Сессионная очередь проверки, изолированная по fingerprint датасета; статусы `To review`, `Under review`, `Review completed` — только рабочие метки, не меняющие баллы и не означающие вину.
- Заметки аналитика, защита от дублей, экспорт очереди в CSV/JSON.
- CSV- и PDF-отчёты (PDF без внешних зависимостей) с брендингом, субъектом, provenance, канонической оценкой, причинами, raw/effective-вкладом, транзакциями, счетами/ролями, паттернами/ограничениями/overlap, хронологией, альтернативными объяснениями и human-review disclaimer.
- Опциональный AI-черновик включается в отчёт только после успешной проверки; отчёты не перезаписывают официальные файлы.

### Анализ графовых сообществ

- Детерминированный Louvain на неориентированной взвешенной проекции без self-переводов; `seed=42`, `resolution=1.0`, greedy-modularity fallback.
- На организаторском датасете: **15 сообществ**, modularity `0.747734`, 0 изолированных счетов.
- Сообщества — только дополнительный структурный контекст. Членство в сообществе не является доказательством вины, мошеннической сети или скоординированности и никогда не изменяет канонические оценки.

<a id="innovations"></a>

## Что отличает TRACE Lite

1. **Temporal circular-flow detection.** Денежные циклы ищутся как простые ориентированные циклы длины 3–6 с строгим хронологическим порядком переходов (каждый следующий шаг позже предыдущего, в пределах 24 часов), ограничением общей длительности и согласованностью сумм на каждом переходе, включая замыкающий. Это не статический поиск циклов в графе, а проверка временной и денежной согласованности движения.
2. **Amount-aware aggregation и split-flow reconstruction.** Агрегация восстанавливает, какие FIFO-сопоставленные входящие переводы могли сформировать консолидированный исходящий поток. Split-flow показывает, как один или несколько сопоставленных входящих потоков распределяются между несколькими получателями. В обоих случаях фиксируются покрытие, задержки и ограничения аллокационной гипотезы.
3. **Monetary matching with bounded allocation.** Общий механизм FIFO-сопоставления для транзакционных признаков, счетов, агрегации и распределения: учитываются только входящие переводы строго раньше исходящих в пределах окна, сумма не превышает фактический объём, входящий поток может распределяться между исходящими, а исходящий — складываться из нескольких входящих. Self-transfers исключены, одинаковые метки времени не трактуются как последовательная пересылка.
4. **Evidence-family risk scoring.** Индикаторы объединены в семейства доказательств; внутри семейства вклад убывает с рангом, поэтому коррелированные сигналы (например, быстрое пересылание и layering similarity, либо пересекающиеся сетевые паттерны) не складываются как полностью независимые. Это снижает двойной учёт и сохраняет возможность точно восстановить итоговый балл из effective-вкладов.
5. **Account-role analysis.** Роли `source`, `intermediary`, `collection`, `distribution`, `circular`, `destination`, `exposure` выводятся из паттернов, базовых признаков посредничества и ограниченной ретроспективной экспозиции. Приоритет primary role: `circular > collection > distribution > intermediary > source > destination > exposure`. Экспозиция к рискованным соседям ограничена и не может самостоятельно поднять счёт до High.
6. **Evidence-grounded investigation assistant.** Copilot получает канонические evidence packets, а не пересчитывает баллы; внешний провайдер опционален, требует согласия, получает минимизированный пакет и проходит проверку схемы, ссылок, идентификаторов, оценок и запрещённых формулировок. При отсутствии ключа, ошибке провайдера или провале валидации используется явно помеченный детерминированный offline-ответ.

### Обнаруженные паттерны

| Паттерн | Количество |
|---|---:|
| Линейные цепочки | 15 |
| Денежные циклы | 2 |
| Агрегация средств | 2 |
| Распределение средств | 4 |
| Повторяющиеся переводы | 3 |
| Скоординированные суммы | 2 |
| Аномальные серии исходящих переводов | 3 |

Паттерны могут пересекаться и делить транзакции: 31 обнаруженный паттерн покрывает 116 уникальных транзакций. Это **не 31 независимое подтверждённое мошенническое дело**; overlap раскрывается в записях паттернов, объяснениях, интерфейсе и отчётах. `strength` отражает качество совпадения доказательств, а не вероятность мошенничества. Подробнее: [`docs/GRAPH_ANALYSIS.md`](docs/GRAPH_ANALYSIS.md) и [`docs/RISK_SCORING.md`](docs/RISK_SCORING.md).

<a id="case-pat-cir-002"></a>

## Пример расследования: PAT-CIR-002

**PAT-CIR-002** — денежный цикл из четырёх счетов и четырёх переводов, возвращающийся к исходному счёту:

```mermaid
flowchart LR
    A["ACC0188"] -->|"T000755 · 214 000 KZT"| B["ACC0007"]
    B -->|"T000758 · 211 900 KZT"| C["ACC0018"]
    C -->|"T000762 · 209 800 KZT"| D["ACC0005"]
    D -->|"T000768 · 207 700 KZT"| A
    classDef participant fill:#0f766e,stroke:#0b1f33,color:#ffffff,stroke-width:1px;
    class A,B,C,D participant;
```

| Шаг | Транзакция | Направление | Сумма | Риск |
|---:|---|---|---:|---|
| 1 | `T000755` | `ACC0188 → ACC0007` | 214 000 KZT | 99 High |
| 2 | `T000758` | `ACC0007 → ACC0018` | 211 900 KZT | 100 High |
| 3 | `T000762` | `ACC0018 → ACC0005` | 209 800 KZT | 100 High |
| 4 | `T000768` | `ACC0005 → ACC0188` | 207 700 KZT | 100 High |

Проверенные наблюдения по канонической записи паттерна:

- **4 счёта**, **4 перевода**; временной интервал `2026-11-24 15:36:38` — `2026-11-24 19:37:14`, длительность **240.6 минуты**.
- Наблюдаемые суммы переводов снижались примерно на **1%** на каждом переходе; максимальное относительное различие между соседними переводами `0.01001`; retention ratio `0.970561` (**≈97.1%**).
- Сила паттерна `strength = 0.9384`; `pattern_risk_score = 96/100`, ранг **#2**.
- Риск-баллы транзакций: **99–100 High** (среднее `99.75`, максимум `100`); максимальный риск счёта — `87` (`ACC0005`, High, роли `circular` и `intermediary`).
- **Overlap:** паттерн делит транзакции `T000758`, `T000762`, `T000768` с линейным паттерном `PAT-LIN-010`; это связанное доказательство, а не независимое происшествие.

Почему это заслуживает дальнейшей проверки: направленные связи замыкаются в цикл, все четыре перевода упорядочены по времени в пределах примерно четырёх часов, а суммы сохраняют около 97% объёма при переходе от счёта к счёту. Сочетание хронологии, направления и согласованности сумм соответствует гипотезе возможного кругового движения средств / layering и объясняет высокий риск-балл.

**Ограничение:** временная и суммовая согласованность цикла может возникать также при возвратах, netting или расчётах (settlement). Паттерн **не устанавливает окончательное происхождение средств и не является подтверждением мошенничества или layering**; требуется проверка человеком.

<a id="architecture"></a>

## Архитектура

TRACE Lite — детерминированный монолит с единственным каноническим конвейером `services/analysis_service.py`. Все страницы интерфейса, отчёты и экспорт используют один и тот же `AnalysisResult`; компоненты не пересчитывают риск-баллы самостоятельно. AI-ассистент является **потребителем** канонических доказательств, а не источником оценок. Community detection — дополнительный структурный контекст.

```mermaid
flowchart TD
    CSV["CSV upload / organizer transactions.csv / demo sample"] --> ING["Validation and normalization<br/>schema checks, row rejection"]
    ING --> FEAT["Transaction and account features<br/>bounded FIFO monetary matching"]
    FEAT --> DETECT["Behavioral pattern detection<br/>graph metrics: pure-Python weighted PageRank<br/>temporal network patterns: linear, circular, aggregation, split"]
    DETECT --> SCORE["Evidence-family aggregation<br/>15 transaction indicators → transaction scores 0–100<br/>15 account indicators → account scores 0–100"]
    SCORE --> EXPLAIN["Account roles + deterministic explanations"]
    EXPLAIN --> RESULT["Canonical AnalysisResult<br/>risk-colored graph · ranked patterns/overlap · linear chains"]
    COMM["Optional Louvain communities<br/>seed 42 · resolution 1.0 · structural context only"] -.-> RESULT
    RESULT --> WORK["Streamlit workspace: Overview, Transactions, Accounts,<br/>Network, Investigation Copilot, Review Queue, Export"]
    RESULT --> EXPORT["Official results.csv and analyst CSV/PDF reports"]
    RESULT --> EVIDENCE["Read-only canonical evidence packets<br/>investigation_service"]
    EVIDENCE --> COPILOT["Investigation Copilot — consumer of canonical evidence only<br/>deterministic offline summary or optional validated DeepSeek-compatible draft<br/>never changes canonical scores"]
    classDef core fill:#e0f2fe,stroke:#0369a1,color:#082f49;
    classDef optional fill:#dcfce7,stroke:#15803d,color:#052e16;
    classDef ai fill:#fef3c7,stroke:#b45309,color:#451a03;
    class CSV,ING,FEAT,DETECT,SCORE,EXPLAIN,RESULT,WORK,EXPORT,EVIDENCE core;
    class COMM optional;
    class COPILOT ai;
```

Ключевые свойства архитектуры:

- **Детерминированность и порядок строк:** один и тот же CSV и конфигурация дают одинаковые признаки, оценки, объяснения и паттерны; перемешивание строк организаторского датасета не меняет результат.
- **Чистый Python для PageRank:** взвешенный PageRank реализован степенной итерацией без зависимости от SciPy; dangling-узлы распределяются равномерно.
- **Защищённый официальный экспорт:** `components/exports.py` и CLI используют общий `services/publication_policy.py`; корневой `results.csv` и `data/processed` заменяются только проверенным организаторским датасетом с конфигурацией по умолчанию, явным намерением и атомарной валидацией.
- **Read-only evidence service:** `services/investigation_service.py` формирует ограниченные evidence packets с provenance references и ограничениями, не пересчитывая баллы.
- **Опциональные сообщества:** `graph/community_detection.py` не влияет на баллы, паттерны или официальный экспорт.
- **Без вымышленной инфраструктуры:** нет базы данных, очередей, внешних API для скоринга или обязательных сетевых вызовов; приложение работает локально.

Полное описание модулей и потока данных: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

<a id="scoring"></a>

## Методология риск-скоринга

Скоринг полностью детерминирован и разделён на два уровня: **транзакции** и **счета**. Каждый уровень использует 15 индикаторов; для каждого сработавшего индикатора рассчитывается сырой вклад:

```text
raw_i = weight_i × severity_i
```

Индикаторы сгруппированы в **evidence families**. Внутри каждого семейства индикаторы сортируются по `raw_i` по убыванию, после чего применяется затухание вклада коррелированных доказательств:

```text
effective_i = raw_i × family_decay ^ rank_i     (family_decay = 0.50, rank с нуля)
score = round_half_up(min(100, Σ effective_i))
```

Итоговый балл — целое число **0–100**. В каждом индикаторе сохраняются и raw-, и effective-вклад, `evidence_family`, `family_rank` и `family_decay_factor`, поэтому итог можно восстановить из разложения. Объяснения используют топ-1–3 причины, отсортированные по effective-вкладу; дополнительные сработавшие признаки показываются отдельно.

Почему коррелированные индикаторы не складываются как полностью независимые доказательства: например, `fast_forwarding` и `layering_similarity` относятся к одному семейству `flow_dynamics` и описывают связанные аспекты одного движения средств; паттерны `linear_flow`, `circular_flow`, `aggregation_flow`, `split_flow` и `coordinated_fanin` входят в `network_structure`; повторяющиеся переводы и round-amount structuring также пересекаются. Затухание внутри family ограничивает двойной учёт, не смешивая независимые семейства. Для счетов `transaction_risk_exposure` ограничена severity `0.5` (не более 4 баллов) и служит только контекстом: соседний риск сам по себе не может привести счёт к High.

Ключевые свойства весов: крупнейшие два транзакционных веса `34 + 32 = 66 < 70`; крупнейшие два счётовых веса `38 + 30 = 68 < 70`; ни один одиночный индикатор не достигает порога High. Порог High требует сочетания нескольких независимых свидетельств.

| Риск | Баллы |
|---|---:|
| Низкий | 0–39 |
| Средний | 40–69 |
| Высокий | 70–100 |

**Риск-баллы — не вероятности мошенничества.** Они отражают силу и сочетание поведенческих и сетевых свидетельств в рамках выбранной методологии. Полные таблицы весов, триггеров, сравнение методов и ablation-анализ: [`docs/RISK_SCORING.md`](docs/RISK_SCORING.md); семантика признаков и порогов: [`docs/FEATURE_ENGINEERING.md`](docs/FEATURE_ENGINEERING.md).

<a id="copilot"></a>

## AI Investigation Copilot

Copilot встроен как **опциональный помощник для черновика расследования**, а не как источник риск-оценок. Его архитектура:

- **Провайдер:** OpenAI-compatible chat completions endpoint; по умолчанию DeepSeek — `https://api.deepseek.com/chat/completions`, модель `deepseek-chat` (проверено в `services/llm_client.py`; значения настраиваются через `LLM_*`).
- **Канонические доказательства:** evidence service выдаёт ограниченный read-only пакет для выбранной транзакции, счёта или паттерна: канонический балл/уровень, вклады, связанные сущности, хронологию, ограничения и provenance references.
- **Минимизация и согласие:** внешний вызов возможен только после явного согласия аналитика и только для проверенного организаторского синтетического датасета; непроверенные загрузки блокируются для внешнего AI. Наружу отправляется только минимизированный evidence packet, не весь датасет и не учётные данные.
- **Валидация ответа:** проверяются JSON-схема, наличие evidence references, допустимость всех упомянутых ID, сохранение канонических оценок и отсутствие запрещённых утверждений (например, «confirmed fraud»). Невалидный ответ не используется.
- **Human-review disclaimer:** успешный внешний ответ получает метку `AI-generated investigation draft — verify against the evidence.`; канонические доказательства всегда отображаются непосредственно из локальных данных.
- **Offline fallback:** без ключа, при отключённом провайдере, ошибке сети/провайдера или провале валидации формируется детерминированная сводка с меткой `Evidence-based automated summary — no external AI service used.`. Это **не** LLM-ответ, и он явно отделён от внешнего AI.

> **Статус live-проверки внешнего LLM:** интеграция реализована и покрыта mocked-тестами, включая fallback при ошибках провайдера, но **живой внешний вызов не проверялся**, поскольку в среде релиза отсутствовал `LLM_API_KEY`. Никакой реальный ответ LLM не заявляется и не фабрикуется. Для проверки live-режима нужен собственный ключ и явное согласие в интерфейсе.

### Безопасная опциональная настройка

Ядро приложения, детерминированный скоринг, отчёты и offline Copilot работают **без API-ключа и без интернета**. Если нужен внешний AI, задайте переменные окружения или Streamlit secrets; никогда не коммитьте реальные ключи.

| Переменная | Назначение |
|---|---|
| `LLM_API_KEY` | Ключ провайдера (секрет; не отображается, не логируется и не экспортируется) |
| `LLM_BASE_URL` | Базовый URL или полный endpoint `/chat/completions` (по умолчанию `https://api.deepseek.com/chat/completions`) |
| `LLM_MODEL` | Имя модели (по умолчанию `deepseek-chat`) |
| `LLM_TIMEOUT_SECONDS` | Таймаут запроса, по умолчанию 30, ограничен 1–120 |
| `LLM_ENABLED` | Явное включение/выключение внешнего провайдера |
| `LLM_JSON_MODE` | Запрос JSON object mode (по умолчанию `true`) |
| `LLM_MAX_RETRIES` | Ограниченные повторы при временных ошибках (по умолчанию 1, 0–2) |

Пример через переменные окружения:

```bash
export LLM_API_KEY="<ваш-ключ>"
export LLM_BASE_URL="https://api.deepseek.com/chat/completions"
export LLM_MODEL="deepseek-chat"
```

Пример `.streamlit/secrets.toml` (файл исключён `.gitignore`; не коммитьте его):

```toml
LLM_API_KEY = "<ваш-ключ>"
LLM_BASE_URL = "https://api.deepseek.com/chat/completions"
LLM_MODEL = "deepseek-chat"
```

Безопасный шаблон без секретов: [`config/llm.example.env`](config/llm.example.env). Чтобы гарантированно использовать offline-режим, не задавайте `LLM_API_KEY` или установите `LLM_ENABLED=false`.

<a id="quick-start"></a>

## Быстрый старт

Проверенная версия Python: **3.12.3**. Зависимости: Streamlit 1.69.0, pandas 3.1.2, numpy 2.5.5, networkx 3.7, plotly 7.3.0, pytest 9.2.0 (SciPy не требуется).

```bash
git clone https://github.com/juliuscaesar100usd/trace-lite.git
cd trace-lite

python3 -m venv .venv

# Linux / macOS:
source .venv/bin/activate
# Windows (PowerShell):
# .venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
# Опционально: точный проверенный lock-файл
# python -m pip install -r requirements-lock.txt
```

Запуск приложения:

```bash
# С активированным virtual environment:
streamlit run app.py

# Или явно через .venv (как в проверенном релизе):
.venv/bin/streamlit run app.py
```

Откройте [http://localhost:8501](http://localhost:8501). При наличии [`transactions.csv`](transactions.csv) в корне приложение автоматически загружает организаторский датасет. Совместимый CSV также можно загрузить через **Upload transaction CSV** в боковой панели; демо-пример находится в [`data/sample_transactions.csv`](data/sample_transactions.csv). Некорректные загрузки показывают контролируемое сообщение об ошибке. Для базового сценария API-ключ не нужен.

<a id="dataset-results"></a>

## Данные и официальные результаты

Организаторский датасет — синтетический/анонимизированный [`transactions.csv`](transactions.csv): **1 000 строк**, **205 счетов**, **52 570 190 KZT**. Организаторские ground-truth метки мошенничества участникам не предоставлены.

### Схема CSV

Обязательные 8 полей:

| Поле | Смысл |
|---|---|
| `transaction_id` | Уникальный идентификатор транзакции |
| `timestamp` | Дата и время операции |
| `sender_account` | Идентификатор счёта отправителя |
| `receiver_account` | Идентификатор счёта получателя |
| `amount` | Положительная сумма перевода (в организаторском датасете — KZT) |
| `channel` | Канал операции: `mobile`, `atm`, `card`, `web` (поддерживаются нормализованные алиасы) |
| `city` | Город операции |
| `sender_account_age_days` | Возраст счёта отправителя в днях |

Валидатор отклоняет строки с отсутствующими/некорректными обязательными полями, дублирующимися `transaction_id`, неположительной суммой или некорректной временной меткой; неизвестный канал, отсутствие города или возраста счёта обрабатываются как предупреждения. Self-transfers принимаются, но исключаются из потоковых доказательств.

### Официальный экспорт

Файл [`results.csv`](results.csv) в корне репозитория — официальный результат соревнования. Он содержит **ровно две колонки**:

```csv
transaction_id,risk_score
```

В файле **1 000** организаторских `transaction_id` и соответствующие целочисленные канонические оценки `0–100`. Экспорт байт-в-байт воспроизводится каноническим конвейером с конфигурацией по умолчанию.

Защищённая команда перегенерации официальных артефактов (только она может обновлять корневой `results.csv` и `data/processed`):

```bash
.venv/bin/python scripts/run_pipeline.py --input transactions.csv --publish-official
```

Она проверяет checksum организаторского датасета, конфигурацию по умолчанию, явное намерение, 1 000 ID, каноническое равенство оценок, схему и выполняет атомарную замену с проверкой до/после. Неофициальные загрузки и нестандартные конфигурации не могут перезаписать официальные файлы; их экспорт идёт в безопасные пути `outputs/`.

Проверка готовности submission:

```bash
.venv/bin/python scripts/validate_submission.py
```

Валидатор read-only: он никогда не перегенерирует и не исправляет официальные файлы. Контрольные SHA-256:

- [`transactions.csv`](transactions.csv): `f57d66c7ef8f2e77e64d79e9f879df2b64f2c5d379cda4788beb7a5a9ce6ef98`
- [`results.csv`](results.csv): `3ed35b6895d7afcef27b5d86de6e6d1ebb2a57645b8041e8f499f6b99dcbfe66`

Скрытые организаторские метки не раскрываются и не используются для расчёта баллов; никакие accuracy/precision/recall-метрики не заявляются.

<a id="verification"></a>

## Проверка и тестирование

| Категория | Что проверено | Фактический результат |
|---|---|---|
| Функциональные автотесты | `pytest`, Python 3.12.3, чистое окружение и свежий venv | **102 passed** (58.70 с в чистом релизе; 57.95 с в чистом Git clone) |
| Submission validator | `scripts/validate_submission.py`, read-only | **PASS 15/15**; официальные checksum и 0 расхождений |
| Синтетическая аналитическая валидация M2A | 20 сконструированных сценариев (позитивные типологии и negative controls) | **20/20 pass**; это не organizer-dataset accuracy |
| Adversarial-диагностика M2B | 7 сценариев неоднозначности (merchant collections, installments, payroll, circular settlement/refund, sparse history, перекрывающиеся hub-паттерны и др.) | 7 сценариев документированы; production-оценки намеренно не перекалиброваны |
| Browser QA M2B | Playwright, реальные сценарии интерфейса | **26 passed / 1 skipped** (live LLM без ключа) **/ 0 failed**; 0 page/console errors; 19 скриншотов |
| Clean-release browser smoke | Чистая копия релиза, свежий venv | **9/9 passed**; 0 page/console errors |
| Официальный экспорт | 1 000 ID, 2 колонки, целые 0–100, каноническое равенство | **0 расхождений**; SHA-256 `results.csv` не изменился |

Функциональные тесты проверяют ingestion, признаки, FIFO-сопоставление, скоринг, объяснения, граф, паттерны, защиту официального экспорта, evidence service, mocked LLM-провайдер и fallback, review queue, отчёты, сообщества и UI. Синтетическая валидация проверяет поведение на специально сконструированных случаях и **не является** оценкой точности на скрытых организаторских метках. Browser QA проверяет реальные пользовательские сценарии, включая загрузку CSV, а не является заявлением о точности детекции.

Команды для воспроизведения:

```bash
# Полный набор автотестов (self-contained fixtures, без ignored handover-директорий)
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q -p no:cacheprovider

# Read-only submission validator
.venv/bin/python scripts/validate_submission.py

# Диагностика M2A и M2B (пишет только в указанные безопасные директории)
.venv/bin/python scripts/m2a_validation.py --output-dir /tmp/m2a_validation
.venv/bin/python scripts/m2b_diagnostics.py --output-dir /tmp/m2b_diagnostics

# Проверка контрольных сумм
sha256sum transactions.csv results.csv
```

В репозитории добавлен лёгкий GitHub Actions workflow [`.github/workflows/ci.yml`](.github/workflows/ci.yml): Python 3.12.3, установка зависимостей, `pytest` и submission validator, без LLM-секретов. Локально эквивалентные команды проверены; результат запуска конкретного workflow на GitHub не заявляется как пройденный до его фактического выполнения там.

<a id="repository-structure"></a>

## Структура репозитория

```text
trace-lite/
├── app.py                  # Streamlit entrypoint: upload, settings, навигация
├── analytics/              # Признаки, FIFO matching, паттерны, скоринг, объяснения, роли
├── components/             # Страницы интерфейса, визуализация паттернов, timeline, отчёты
├── core/                   # Конфигурация, константы, схема, исключения
├── graph/                  # Граф, PageRank, chains, Louvain-сообщества
├── ingestion/              # Безопасная загрузка CSV, нормализация, валидация
├── services/               # Канонический pipeline, evidence service, Copilot, LLM, экспорт, очередь
├── scripts/                # CLI pipeline, профилирование, валидация, диагностика, сборка черновика
├── tests/                  # 102 автотеста и tracked regression fixtures
│   └── fixtures/milestone2a/
├── docs/                   # Архитектура, скоринг, граф, признаки, данные, тестирование
├── assets/                 # Оригинальный SVG-баннер и оптимизированные скриншоты
│   ├── banner.svg
│   └── screenshots/
├── submission/             # Черновые материалы описания, сценарий демо, чек-лист
├── config/llm.example.env  # Безопасный шаблон без секретов
├── data/
│   ├── sample_transactions.csv
│   └── processed/          # Официальные обработанные артефакты
├── .github/workflows/ci.yml
├── transactions.csv        # Организаторский синтетический датасет
├── results.csv             # Официальный результат: transaction_id,risk_score
├── requirements.txt        # Runtime и test dependencies
├── requirements-lock.txt   # Проверенный lock-файл
├── README.md               # Основная премиальная документация (русский)
└── README_EN.md            # Краткая английская версия
```

Ключевые директории:

- `analytics/` — детерминированные признаки, bounded FIFO matching, 7 типов паттернов, evidence-family скоринг и объяснения.
- `components/` — Streamlit-страницы, Pattern Explorer, timeline, review queue, экспорт и отчёты.
- `core/` — immutable `AnalysisConfig`, веса, evidence families, пороги и словари продуктовых констант.
- `graph/` — построение ориентированного графа, метрики, линейные chains и опциональные сообщества.
- `ingestion/` — чтение CSV, проверка схемы, отклонение некорректных строк и нормализация.
- `services/` — единый конвейер анализа, защита официального экспорта, evidence packets, Copilot, отчёты и review queue.
- `scripts/` — воспроизводимые CLI-команды, валидатор, диагностика и генерация черновика описания.
- `tests/` — функциональные тесты и self-contained regression fixtures в `tests/fixtures/milestone2a/`.
- `docs/` — подробная техническая документация.
- `assets/` — оригинальный баннер `banner.svg` и подлинные оптимизированные скриншоты.
- `submission/` — черновые материалы для команды: `TRACE_LITE_PROJECT_DESCRIPTION_DRAFT.pdf` (не финальный документ), сценарий видео и чек-лист.

### Документация

| Документ | Содержание |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Архитектура, порядок pipeline, ответственность модулей, детерминированность и безопасность. |
| [`docs/RISK_SCORING.md`](docs/RISK_SCORING.md) | Полная методология скоринга, веса и триггеры всех индикаторов, сравнение методов, роли и объяснения. |
| [`docs/GRAPH_ANALYSIS.md`](docs/GRAPH_ANALYSIS.md) | Граф, FIFO monetary matching, линейные/циклические/агрегационные/split паттерны, сообщества и ограничения. |
| [`docs/FEATURE_ENGINEERING.md`](docs/FEATURE_ENGINEERING.md) | Семантика признаков, self-transfers, одинаковые timestamps, LOO-базовые линии и пороги. |
| [`docs/DATA_ANALYSIS.md`](docs/DATA_ANALYSIS.md) | Профиль организаторского датасета и воспроизводимость. |
| [`docs/TESTING_REPORT.md`](docs/TESTING_REPORT.md) | Автотесты, regression fixtures, синтетическая валидация, browser QA и validator. |
| [`docs/IMPLEMENTATION_REPORT.md`](docs/IMPLEMENTATION_REPORT.md) | Сводка реализации по milestones и ограничения. |
| [`submission/DEMO_VIDEO_SCRIPT.md`](submission/DEMO_VIDEO_SCRIPT.md) | Сценарий демонстрационного видео (видео ещё должно быть записано командой). |
| [`submission/SUBMISSION_CHECKLIST.md`](submission/SUBMISSION_CHECKLIST.md) | Чек-лист оставшихся действий команды перед сдачей. |
| [`submission/TRACE_LITE_PROJECT_DESCRIPTION_DRAFT.pdf`](submission/TRACE_LITE_PROJECT_DESCRIPTION_DRAFT.pdf) | Черновик описания проекта; **не является финальным submission-документом** и требует заполнения оставшихся полей команды. |

<a id="ethics"></a>

## Этика и ограничения

- **Ответственность человека.** TRACE Lite — система поддержки решений аналитика. Все помеченные активности требуют проверки человеком; статусы review queue и AI-черновики не являются решениями и не меняют канонические оценки.
- **Скрытые ground-truth метки.** Организаторские метки мошенничества не предоставлены участникам, поэтому точность, precision, recall и F1 не рассчитываются и не заявляются. Риск-баллы — не вероятности мошенничества.
- **Возможны ложноположительные срабатывания.** Эвристические паттерны могут совпадать с легальным поведением: merchant collections, установленные платежи, payroll, treasury-распределение, возвраты, netting и settlement. Сценарии неоднозначности документированы в `scripts/m2b_diagnostics.py`; production-оценки намеренно не перекалиброваны под них.
- **Sparse account history.** Для счетов с короткой историей базовая линия имеет низкую уверенность или отсутствует; отсутствие отклонения не доказывает легитимность, а единичный перевод не даёт основания для заявления о deviation.
- **Ограничения FIFO matching.** Сопоставление входящих и исходящих потоков — ограниченная аллокационная гипотеза в пределах окна и сумм; оно не доказывает происхождение средств, контроль над счётом или умысел. Self-transfers исключены; одинаковые timestamps не считаются последовательной пересылкой.
- **Круговые расчёты и возвраты.** Легитимные refunds, netting, settlement и treasury-операции могут формировать циклы, агрегацию или распределение, похожие на паттерны. `PAT-CIR-002` не доказывает layering или мошенничество.
- **Сообщества — только структура.** Членство в Louvain-сообществе не означает вину, мошенническую сеть, координацию или повышенный риск; modularity не доказывает wrongdoing, а сообщества не изменяют оценки.
- **Ограничения AI-объяснений.** Даже прошедший валидацию AI-ответ — черновик, который может содержать ошибки; канонические доказательства и оценки всегда отображаются из локальных данных. Live-проверка внешнего провайдера не выполнена без ключа; offline fallback не является LLM-ответом.
- **Синтетические данные и границы применимости.** Используется синтетический/анонимизированный организаторский датасет; реальные персональные финансовые данные не включены. Конвейер настроен и проверен на датасете порядка 1 000 строк; интерфейс ориентирован на desktop (проверялся на 1440×950 и 1024×768), а состояние review queue/Copilot хранится в рамках сессии и не персистится в базе данных. Аутентификация и промышленное развёртывание не реализованы.

<a id="team"></a>

## Команда

**Команда Shubarkudyk**

- **Zhetibayev Arsen** — Капитан команды
- **Aslanuly Sultanbi** — Участник команды

Репозиторий: [github.com/juliuscaesar100usd/trace-lite](https://github.com/juliuscaesar100usd/trace-lite)

---

<p align="center"><b>Follow the money. Reveal the network. Protect the people.</b></p>
