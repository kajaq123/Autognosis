# Issues and TODOs — jedno miejsce do sprawdzania

> Rój dopisuje tutaj wszystkie issue, TODO i pytania otwarte.
> Format: `## [ID] Tytuł` + opis + `Status: open|in-progress|done`.

## [I-001] Implementacja rdzenia role-free w `src/`
Zaimplementować klasę roju i agenta zgodnie ze `SPEC.md`. Agent musi mieć
`role=None` domyślnie i zero hardkodowanych person.
Status: open

## [I-002] Prywatna pamięć per agent
Każdy agent własny plik w `memory/`, narzędzia `remember()`/`recall()`
nie mogą czytać pamięci innego agenta. Trwałość między runami.
Status: open

## [I-003] Koordynacja bez lidera
Wiadomości + wspólna tablica. Żadnego „orchestrator", „critic", „solver"
w kodzie jako domyślnej roli.
Status: open

## [I-004] Role tylko od użytkownika
`role_prompt` z zewnątrz jako jedyny wyjątek. Po runie role nie mogą
zostać w pamięci agenta jako stała tożsamość.
Status: open

## [I-005] Endpointy i klucz z configu
`config.json` z base_url/model; klucz pobierany w runtime, nie na dysku.
Status: open

## [I-006] Testy
Testy potwierdzające: brak ról, izolacja pamięci, `finish()` kończy run.
Status: open

## [I-007] Porównanie z single-agentem
Zmierzyć, czy 4-agentowy przebieg bije jednego agenta na tym samym zadaniu.
Status: open

## [I-008] Podłączenie konta GitHub
Repo jest lokalne na z440. Użytkownik podłączy konto później — dodać remote
bez zmiany historii commitów.
Status: open
