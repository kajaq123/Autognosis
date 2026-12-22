# LLM Swarm Harness (role-free)

> Status: SZKIC — implementacja tworzona przez 4-agentowy rój.
> Repo lokalne na z440. Konto GitHub zostanie podłączone później.

Cel: harness dla roju LLM, w którym **żaden agent nie ma roli, persony, stanowiska
ani przypisanej funkcji**, dopóki użytkownik nie zada jej jawnie w prompcie.

## Prawa (nienegocjalne)

1. Brak hardkodowanych ról. `role=None` dla każdego agenta.
2. Pełna wolność agentów: sami wybierają działania, narzędzia, rozmówców i koniec pracy.
3. Rola istnieje tylko wtedy, gdy użytkownik jawnie ją poda w `role_prompt`.
4. Każdy agent ma **własną, trwałą pamięć**, nie dzieloną z innymi.
5. Koordynacja wyłącznie przez wiadomości i wspólną tablicę; brak lidera i stałej kolejności.
6. Jedno wspólne zadanie; koniec następuje przez wywołanie `finish()`.
7. Endpointy OpenAI-compatible (lokalne Strata) konfigurowane z pliku, nie na sztywno.

## Struktura (do uzupełnienia przez rój)

- `src/` — kod
- `tests/` — testy
- `SPEC.md` — specyfikacja architektury
- `ISSUES.md` — **wszystkie** issue, TODO i pytania otwarte

## Uruchomienie (do uzupełnienia)

```bash
python3 -m src.main
```
