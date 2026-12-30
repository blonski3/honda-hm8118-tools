# honda-hm8118-tools

Dwie niezależne aplikacje na Windows 11 (Python 3.12, Tkinter).

| Katalog | Co to jest | Najnowsza wersja w repo | Następna |
|---|---|---|---|
| [`honda_tester/`](honda_tester/) | Diagnostyka Hondy Civic EJ6 1996 (D16Y7) przez ELM327 lub kabel KKL: Live, trasa, logi, moc, testy | **5.16** | P7, po wyborze użytkownika |
| [`hm8118_app/`](hm8118_app/) | Pomiar kondensatorów mostkiem LCR HM8118: C / ESR, partie, formowanie (DP832A), wykresy, raport HTML | **0.14** | |
| [`docs/`](docs/) | Dokumenty z planem prac dla obu aplikacji | | |

## Honda: tester Civica EJ6

![Live](docs/screenshots/honda_live.png)
![Moc i moment](docs/screenshots/honda_moc.png)

_Zrzuty z trybu symulatora, z czcionką Open Sans. Na Windows 11 domyślna jest Segoe UI, a własną można wybrać w ustawieniach._

- **Live**: kafelki, wykresy i alarmy; profile ustalają, co i jak często jest czytane.
- **Trasa i Dojazd**: nagrywanie jazdy do CSV w formacie Car Scannera, raport i historia przejazdów.
- **Logi**: wykresy, pokrycie danych, analiza, wykresy PNG, tabela do Excela.
- **Osiągi**: moc i moment z pary przejazdów (zakres, ocena A/B/C, SAE J1349), przyspieszenie, opory auta z wybiegu.
- **Testy**: kody błędów, monitory, sondy O2, ładowanie, „Wszystkie testy” z raportem i bazą auta.
- **Protokół Hondy** przez kabel KKL: czas wtrysku, IACV, ELD, alternator.

## HM8118: tester kondensatorów

Mierzy C, ESR i tanδ mostkiem R&S HM8118 i ocenia, czy używany kondensator jeszcze się nadaje.

![Miernik C / ESR](docs/screenshots/hm8118_meter.png)
![Partia kondensatorów](docs/screenshots/hm8118_batch.png)
![Przemiatanie](docs/screenshots/hm8118_sweep.png)

- pojedynczy pomiar i pomiar ciągły, porównanie z wartością nominalną i typowym ESR
- partie z wykresami, podziałem na biny, eksportem CSV / XLSX i porównaniem partii
- przebiegi po częstotliwości, poziomie AC, napięciu DC i czasie
- formowanie kondensatorów zasilaczem Rigol DP832A, raport HTML
- motyw ciemny lub jasny jak w Windows 11, rozmiar 90–150 %, symulator bez sprzętu

_Zrzuty z trybu symulatora, z czcionką Open Sans. Na Windows 11 domyślna jest Segoe UI._

## Uruchomienie na Windows 11

**Bez instalowania Pythona:** pobierz `HondaTester.exe` albo `HM8118Tester.exe` z [Releases](../../releases/latest), wrzuć do osobnego folderu i uruchom. Pliki nie są podpisane, więc Windows może pokazać ostrzeżenie SmartScreen („Więcej informacji” → „Uruchom mimo to”).

Ze źródeł:

1. Zainstaluj Python 3.12 z python.org.
2. Pobierz repo: **Code → Download ZIP** i rozpakuj.
3. Honda: uruchom `honda_tester\start.bat`.
4. HM8118: uruchom `hm8118_app\run_app.bat` (za pierwszym razem sam utworzy `.venv`).

Biblioteki doinstalują się same. Obie aplikacje mają tryb symulatora, więc działają bez sprzętu.

## Kolejność wersji: honda_tester

| Wersja | Stan |
|---|---|
| 5.12 | Starsza. Do niej odnosi się dokument o Civicu |
| 5.13 | Pierwszy commit w repo. To 5.12 z wersją w nazwie pliku CSV i bez komunikatu o Moście Wi-Fi |
| 5.14 | P1–P3: pokrycie danych i czytelne komunikaty, profile odczytu, Live z alarmami |
| 5.15 | P4–P6: pomiar mocy parami w obie strony, wybieg, baza auta, nowe Ustawienia, realistyczny symulator, wygląd Windows 11. Testowana na symulatorach ELM i KKL, bez auta i bez Windows. Zmiany: [README_PL.md](honda_tester/README_PL.md) |
| **5.16** | **Najnowsza, kod w repo.** Lekko zaokrąglone rogi i wybór czcionki w ustawieniach; logika i pomiary bez zmian |
| później | P7: nowe funkcje, po wyborze użytkownika |

Uwaga: [dokument o Civicu](docs/Weryfikacja_statusu_Civic_EJ6.md) nazywa pierwszy etap „5.13”. Ten numer jest już zajęty, więc etapy z dokumentu są przesunięte o jeden: 5.13 → 5.14, 5.14 → 5.15.

## Kolejność wersji: hm8118_app

| Wersja | Stan |
|---|---|
| 0.10 | Starsza, kod w historii repo (pierwszy commit) |
| 0.11 | Pominięta w repo, jej funkcje są w 0.12, napisane od nowa z opisu. Oryginał istniał tylko jako skrypt `patch_hm8118_v0_11b.py`, którego tu nie ma. Opis: sekcja 5 [handoffu](docs/HM8118_handoff_v0.12_instrukcje.md) |
| 0.12 | Zadania A–F z handoffu. Testowana na symulatorach, bez prawdziwego HM8118 i DP832A. Zmiany: [README.txt](hm8118_app/README.txt) |
| 0.13 | Nowy wygląd Windows 11, motyw jasny i ciemny; nowa wersja nie nadpisuje ustawień |
| **0.14** | **Najnowsza, kod w repo.** Lekko zaokrąglone rogi i wybór czcionki w ustawieniach; logika i pomiary bez zmian |

## Zmiany względem oryginalnych plików

Autor, identyfikator użytkownika Windows, adres MAC adaptera i prywatny link zastąpiono neutralnymi wartościami. Poza polem autora kod jest taki sam jak w paczkach 5.13 i v0.10.
