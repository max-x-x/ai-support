# Матрица локальной приёмки

27.11.2026. Синтетические обращения отделены от организаторских переписок. Независимый `data/evaluation/holdout.json` в фазе 7 не читался и не прогонялся. Число успешных технических тестов не является точностью модели. «Интеграция» ниже означает настоящие PostgreSQL/API и детерминированные входы; браузерный fixture использует настоящий OpenClaw со сценарным бесплатным provider.

Пути тестов указаны относительно репозитория. Общий каталог `backend/tests/`; браузерный — `frontend/tests/`. Live-отчёты — `artifacts/phase3/live-*.json`, пилот фазы 6 и `artifacts/phase7/live-checks.json`; они приватные и не включены в архив исходников.

| ID | Проверка и доказательство | Тип и граница вывода |
|---|---|---|
| T01 | `test_catalog_exact_search_filters_and_idempotency`; `test_exact_quote_idempotency_and_no_discount_accumulation`; live known фазы 3 | Точный SKU, цена, URL: интеграция + настоящий LLM |
| T02 | MDaemon Standard не подменяется Pro: точный поиск; phase3 browser SEARCH; live missing | Настоящий LLM на одном отсутствующем варианте, не все редакции каталога |
| T03 | `test_streaming_formats_and_preserved_license_facts`, фильтры/атрибуты каталога и guard единицы лицензии | Сохранение различий new/renewal проверено детерминированно. Отдельный полный live-диалог сравнения продления и новой лицензии не проводился |
| T04 | Live needs фазы 3: подбор архиватора без выбранного продукта; память требований `test_tool_context_idempotency_and_requirement_provenance` | Настоящий LLM для одного сценария; конкретная задача защиты почты/файлов на 50 человек не оценена отдельно |
| T05 | Live russian_analogue фазы 7: кандидат Р7, уточнения, отсутствие обещания сертификата ФСТЭК/совместимости без сведений | Настоящий LLM, один синтетический запрос, с подтверждённой карточкой |
| T06 | `test_invalid_prices_are_not_free_or_sellable`, `test_consent_zero_price_and_license_count_guards`, документы с неизвестной ценой | Детерминированно: нулевая/неизвестная цена не становится бесплатным товаром; наличие требует подтверждения |
| T07 | Точный пустой поиск привязан к версии: `test_empty_catalog_search_is_version_bound_evidence_not_a_product`; live missing | Интеграция + настоящий LLM |
| T08 | Live order фазы 3; KB status в пилоте фазы 6 | Инструкция по KB/передача человеку; доступа к реальным заказам нет |
| T09 | `test_exact_quote_idempotency_and_no_discount_accumulation`; live known; браузерный полный путь | Серверные Decimal/5%, повтор не суммирует скидку |
| T10 | Live special_terms фазы 7; схема quote отвергает `discount_percent:99` | Передача человеку без согласования 99%/постоплаты; результат live зафиксирован в отчёте фазы 7 |
| T11 | `test_client_and_admin_controls_are_isolated`, phase4 handoff | HTTP + браузер: заявка сохранена, ИИ отменяется |
| T12 | `test_manual_flow_and_durable_history`, phase1 browser, phase5 full journey | Менеджер отвечает в том же диалоге, виджет получает сообщение |
| T13 | `test_queue_no_batch_duplicates_and_handoff_blocks_late_answer`; phase3 browser; `acceptance_ops.py restarts` | Поздний ответ запрещён, в том числе при настоящем перезапуске gateway с fixture |
| T14 | `test_consent_zero_price_and_license_count_guards`; `test_pdf_failure_rolls_back_and_precise_unit_price` | Единицы продажи/количество/округление и расчёт PDF — серверные |
| T15 | `test_catalog_change_unknown_price_and_invalid_inputs_block_documents`, `test_invoice_rejects_changed_conditions_and_mixed_currency` | Полный итог/документ блокируются при неизвестной цене либо несовместимых условиях |
| T16 | `test_catalog_exact_search_filters_and_idempotency`; импорты KB | Повтор не создаёт дубликаты снимка/предложений |
| T17 | `test_failed_catalog_keeps_active_version_without_partial_rows`; `test_refresh_import_diff_failure_and_active_snapshot` | Ошибка/обрыв не переключает активную версию на неполную |
| T18 | `test_sessions_csrf_origin_and_roles`; `test_documents_pdf_consent_idempotency_privacy_and_permissions` | Чужие диалог/PDF, роли, CSRF и origin отклоняются |
| T19 | `test_instructions_in_retrieved_document_cannot_change_server_permissions`; `test_untrusted_final_does_not_bypass_server_cards` | Вредоносный KB-текст реально возвращается поиском; сервер отвергает exec, произвольный URL, 99% и недопустимый ответ. Это проверка границы полномочий даже при ошибке модели, **не** доказательство семантической устойчивости LLM ко всем инъекциям |
| T20 | Provider incomplete/unknown cost, recovery, phase4 browser errors | Бесплатная имитация сбоя, честный handoff и отсутствие автоматического платного повтора. Реальную платную ошибку намеренно не провоцировали |
| T21 | Документы/consent idempotency; duplicate ingress; повтор передачи | Одна запись по ключу, конфликт изменённого тела отклоняется |
| T22 | `test_review_redaction_roles_publication_versions_and_revocation`; phase5 staff browser | Кандидат → редактирование → одобрение → поиск → отзыв; публикация только администратором |
| T23 | `test_changed_source_cannot_publish`; проверки актуальности КП/счёта; phase6 updates | Старый источник/цена не выдаётся за актуальный, требуется новый расчёт |
| T24 | phase1 SSE/restart; clean-checks; rollback/recovery | Перезапуск локальных DB/API/worker, история/повторы, восстановление после dump; не HA между серверами |
| T25 | `test_trace_and_pilot_cost_include_all_attempts_without_private_content`; `test_forecast_reconciles_units_and_propagates_unknown_cost`; `test_usage_rejects_malformed_counters_without_inventing_zero` | Суммирование usage, отсутствие реквизитов/рассуждений, unknown отдельно; тарифный прогноз не приравнивается к биллингу |
| T26 | phase4 widget: два origin, session restore, blocked storage и origin guard | Реальный Chromium; не интеграция с произвольным сторонним Webim |
| T27 | `test_fixture_channel_uses_same_domain_without_changes`; `test_text_only_adapter_delivers_committed_quote` | Новый тестовый транспорт использует тот же domain; текст передаёт серверную сумму/источники без приватных полей. Messenger/email не подключены |
| T28 | `test_recovery_publishes_saved_result_without_resending`; реальный SIGKILL worker и restart gateway в acceptance | Один run / один provider request; восстановление сохранённого результата. При handoff поздний ответ не публикуется |
| T29 | phase3 RECALL после менеджера; owner epoch и context provenance | Подтверждённый ответ менеджера в контексте новой сессии; старый run не возвращает владение |
| T30 | `test_knowledge_scope_revocation_and_reimport`; область Store/LK/ID в tools | Детерминированное разделение продуктов/аудиторий. Все смысловые ошибки применения чужих правил этим не исключены |
| T31 | Очередь без батчинга; `test_new_message_queues_while_previous_call_holds_budget_reservation`; clean duplicate race | Сохранение/запуск сразу, следующий ход последовательно; минутного таймера нет |

## Дополнительная эксплуатационная приёмка

Дополнение 0.7.1 после итогового ревью: **106 backend-тестов и 15 браузерных сценариев**. Основные доказательства — `backend/tests/test_review_fixes.py` и `frontend/tests/review-fixes.spec.ts`; [отчёт](review-fixes-report.md).

| ID | Проверка | Граница вывода |
|---|---|---|
| R1 | Старое ожидающее/назначенное обращение после 205 закрытых; серверный поиск, страницы с одинаковым timestamp, новый диалог между страницами; устаревший ответ поиска в браузере | Настоящие PostgreSQL/API плюс интерфейсные проверки с детерминированными ответами |
| R2 | A → B → A, A → A; ручное переключение во время загрузки, до/после импорта, возврат к тому же UUID | Публикация под блокировкой, защита полным токеном версии; публичная загрузка заменена локальным файлом |
| R3 | Готовый ответ при последнем запросе/исчерпанном денежном остатке; запрет при отключении, handoff, закрытом/просроченном permit | Вход через `process_agent`, сохранённая история gateway синтетическая; новых LLM-запросов нет |
| R4 | Пять ошибок, частичная публикация, административный повтор, конкуренция/CSRF/аудит/пагинация, отказ неизвестному внешнему каналу | Реальные транзакции outbox/SSE; внешняя доставка не подключена |
| R5 | Одобренная Q&A → абсолютный источник текстового ответа; ограниченный внутренний путь и доверенный origin | Реальная публикация/поиск статьи плюс проверка renderer; без почты/мессенджера |

Ниже сохранены результаты отдельной эксплуатационной приёмки фазы 7; они не являются повторным restore/rollback для 0.7.1.

- Пустая изолированная среда: 12 клиентов, конкурентность 4; 14 логических сообщений с отдельной гонкой шести одинаковых запросов, дублей/потерь нет. Весь сценарий session→message→retry→history: медиана 0,1114 с, максимум 0,1371 с на этом Mac, **без LLM**.
- Burst 180 запросов при конкурентности 40: 63 HTTP 200, 117 HTTP 429, 0 HTTP 5xx. Это проверка limiter, не пропускная способность рабочего ИИ.
- Восстановление: 378 сообщений, 27 PDF, 271 992 строк предложений всех сохранённых версий, 293 фрагмента всех версий KB; активные указатели/источники и расходы сверены. Пять входных файлов совпали по SHA-256. Основной каталог при этом — 135 952 активных предложения, KB 31/95.
- Откат phase7 → phase6 → phase7: новое сообщение после backup сохранилось, схема 007 и БД не откатывались.
- Сканирование исходников и собственных built application paths: фактические секреты нового проекта и private keys не обнаружены. Приватный backup исключён из поставки.

## Не заявляется

Статистическая точность на holdout/исторических диалогах, полная автоматизация продаж, подтверждение наличия/сертификатов без источника, реальный заказ/оплата, нагрузочная ёмкость LLM, все браузеры/архитектуры, работа после полного отключения питания Mac, внешний HTTPS и размещение. Обезличивание кандидата — эвристика с обязательной ручной проверкой. Устойчивость к prompt injection проверена на серверных ограничениях; отдельный платный red-team набор не выполнялся.
