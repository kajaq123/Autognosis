# Specyfikacja — role-free LLM swarm harness

## 1. Model agenta

Agent to proces posiadający:

- `id` — tożsamość, **nie** rola,
- prywatną pamięć (własny magazyn, niedostępny dla innych agentów),
- zestaw narzędzi (wybieranych przez agenta, nie narzuconych jako „funkcja"),
- wiadomości (jedyny kanał koordynacji).

Agent **nie ma** pola `role` ustawionego przez kod. Domyślnie `role = None`.
Jeśli użytkownik poda `role_prompt`, wartość jest wstrzykiwana do promptu jako
jedyny dopuszczalny wyjątek i znika po zakończeniu runu.

## 2. Topologia

Brak lidera, brak orchestratora, brak stałej kolejności. Agenci sami decydują,
kogo zapytać i kiedy odpowiedzieć. Koniec runu: `finish(answer)`.

## 3. Pamięć

`memory/<agent_id>.jsonl`, dopisywanie w trybie append. Agent ma narzędzia
`remember()` i `recall()` działające **wyłącznie** na jego własnym pliku.
Żadne narzędzie nie czyta pamięci innego agenta.

## 4. Endpointy

Konfiguracja z `config.json` (base_url, model, klucz). Klucz pobierany w runtime,
nigdy zapisywany na dysk. Wsparcie dla wielu endpointów i rozdzielania agentów.

## 5. Bezpieczeństwo

- Ścieżki narzędzi plikowych ograniczone do katalogu repo.
- Klucz API nie logowany.
- Budżet tokenów i limit czasu runu.

## 6. Obserwowalność

Strumień zdarzeń (`events.jsonl`) z każdym wywołaniem narzędzia, wiadomością,
zmianą pliku i zakończeniem. Monitor webowy czyta ten strumień.

## 7. Otwarte decyzje

Zob. `ISSUES.md`. Rój sam dopisuje tam nowe pozycje i statusy.
