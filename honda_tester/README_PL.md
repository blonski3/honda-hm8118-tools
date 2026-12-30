# Honda EJ6 tester 5.16

Tester K-line / ELM327 dla Hondy Civic EJ6 1996 (D16Y7). Python 3.12, Windows. Tylko odczyt; kody kasuje się osobnym przyciskiem po potwierdzeniu.

## Uruchomienie
1. `start.bat` (instaluje pyserial, matplotlib i sv-ttk, uruchamia program). Ręcznie: `py -3.12 -m pip install pyserial matplotlib sv-ttk`, `py -3.12 honda_kline_gui.py`.
2. Wybierz adapter: **ELM327** (Bluetooth / USB) albo **Kabel KKL**, potem port i **Połącz**. „Skanuj BT” znajdzie adapter ELM.
3. Bez auta: zaznacz **Symulator**. Działają wszystkie karty, także pomiar mocy, wybieg i przyspieszenie.
4. Nowsza wersja: rozpakuj ją na stary folder. `kkl_gui_config.json` (ustawienia, kalibracja, baza auta) i folder `logs` zostają.

## Co czyta który adapter
| | ELM327 | Kabel KKL |
|---|---|---|
| Protokół | OBD2 | OBD2 i protokół Hondy |
| Szybkość | ok. 5 odczytów/s | OBD2 ok. 8/s, Honda ok. 20/s |
| Dodatkowo | napięcie | ELD, alternator, czas wtrysku, IACV, flagi (hamulec, A/C, pompa) |

## Karty
- **Terminal** – presety do dalszych badań i ręczne komendy. Opis i lista komend pod wyborem presetu. `WAIT 6000` = pauza.
- **Testy** – „Wszystkie testy → raport” dobiera kroki do adaptera. Osobno: osiągi na drodze, testy na postoju, testy do auta (KKL), protokół Hondy.
- **Live** – wybierz **Profil** (Jazda, Dolot, Mieszanka, …): ustawia dane, kafelki, wykres i okno czasu. Kafelek pokazuje rzeczywisty odstęp, a szarzeje, gdy odczyt jest stary. Alarmy: temperatura, napięcie, korekta paliwa, nowy kod, kontrolka silnika. „Własny profil…” zapisuje własny zestaw, „Ustaw to w Car Scannerze” podaje te same czujniki dla telefonu. „Szybki: 1–3 wartości” czyta wyłącznie wybrane dane.
- **Trasa** – nagrywanie jazdy i raport. **Profil** ustala, co i jak często jest czytane. Znacznik: spacja albo M. Start przy zgaszonym silniku = najpierw odczyt referencyjny MAP (ok. 2 s, nic nie rób) i kalibracja przepustnicy (niebieski pasek: „wciśnij pedał”, potem „puść pedał”; bez reakcji przez 20 s – pominięta).
- **Logi** – CSV z Car Scannera, Live i Trasy: wykresy z zakresami w tle, analiza, wykresy PNG, hamownia z logu, tabela do Excela.
- **Czujniki** – lista jak w Car Scannerze: z ECU, wyliczane, Honda, własne i reszta standardu OBD2.
- **Ustawienia** – grupy: Auto, Adaptery, Trasa i Live, Moc i spalanie, Alarmy, Baza auta, Zaawansowane. Przy każdym polu jest opis i źródło wartości.

## Zmiany w 5.16

Lekko zaokrąglone rogi (przyciski, pola, zakładki, kafelki, wykresy, słupki). Ustawienia → Wygląd: wybór czcionki z podglądem i powrotem do domyślnej (działa też na wykresach). Nowe pliki `rounding.py` i `fonts.py`. Logika bez zmian.

## Zmiany w 5.15
- **Nowy wygląd** w stylu Windows 11: ciemny motyw, ostry obraz przy skalowaniu 125–200 %, własna ikona. Motyw instaluje `start.bat`; bez internetu program działa w prostszym wyglądzie. Kolory i styl są w nowym pliku `ui_theme.py`.
- **Moc i moment** (Testy): przejazdy liczone parami w obie strony, na 2. biegu 2000–6000 rpm albo na 3. do ok. 4000 rpm. Program mówi, czy przejazd jest zaliczony, dlaczego odrzucony i co dalej. Poniżej 75 °C nie liczy. Wynik: moc silnika i osobno na kołach, zakres ±, ocena A / B / C z powodami, pasmo niepewności na wykresie i porównanie z wcześniejszą sesją. Moc z MAP jest obok, nie wchodzi do wyniku.
- **Zakres ±** liczony z: masa ±40 kg, straty 11–15 %, toczenie ±0,002, a bez pary także nachylenie ±0,5 %.
- **SAE J1349:** wpisz temperaturę na zewnątrz, a wynik poda też moc skorygowaną (ciśnienie = MAP odniesienia, bez wilgotności).
- **Wybieg: opory auta** (Testy): na luzie od 90 do 50 km/h w obie strony. Wyznacza Crr i Cd·A, zapis po zgodzie. Opory toczenia są teraz w Ustawieniach.
- **Skala VE:** po parze z oceną A program proponuje wartość, przy której moc z MAP zgadza się ze zmierzoną. Zmiana tylko po zgodzie.
- **Baza auta** jest w pliku ustawień i zapisują ją udane testy (data, wersja, adapter, raport). „Wszystkie testy” pomija to, co już wiadomo o tym ECU i adapterze; „także znane testy” robi wszystko. Wpis albo całą bazę można usunąć. Symulator bazy nie zmienia.
- **Kroki testów:** odczyt MAP osobno od kalibracji przepustnicy, więc MAP jest mierzony zawsze, a pedał tylko, gdy kalibracji nie ma w bazie. Skan pamięci wróci raz, przy pracującym silniku.
- **Poprawione dane:** przepustnica pełna 92,2 % (własna kalibracja zostaje), przełożenia 22,5 / 29,0 / 37,8, LO alternatora wystąpiło 28.12, LTFT +4,7 %, zgodność metod mocy. „Przełożenia z otwartego logu” liczy je z Twojej jazdy.
- **Symulator:** realistyczna jazda (bieg jałowy, przyspieszanie, stała prędkość, pełny gaz, hamowanie silnikiem), rozgrzewanie, napięcie, sondy; te same wartości w OBD2 i protokole Hondy. Kod błędu tylko z opcją „symuluj błąd”. Odtwarzanie logu CSV.

## Zmiany w 5.14
- **Pokrycie danych:** po otwarciu logu karta Logi pokazuje, ile próbek ma każda seria, co ile sekund i od–do której minuty, oraz ostrzeżenia. „Koniec” jest podawany tylko, gdy odczyt sięga ostatnich 30 s logu; inaczej „ostatni odczyt 63 °C w 1,1 min”. Średnie z krótkich serii mają dopisany zakres.
- **CSV w układzie poziomym** (Car Scanner CSV #2 i #3) jest rozpoznawany: program prosi o eksport jako CSV #1. `read_log` bez zmian.
- **Hamownia z logu** podaje powód, gdy nie ma przejazdu (za rzadkie próbki, brak pełnego gazu, za mały wzrost obrotów).
- **Komunikaty** mówią, co się stało i co zrobić. Szczegóły techniczne są w logu sesji. Pasek stanu podaje nazwę trwającego zadania.
- **Karty** w kolejności: Trasa, Live, Logi, Testy, Czujniki, Ustawienia, Terminal. Zakończone testy Hondy przez ELM: Terminal → „Archiwum”.
- **Profile odczytu** (Live, Trasa, Dojazd): 10 wbudowanych i własne. Główne dane są czytane w każdym cyklu, towarzyszące po jednej na cykl. Przewidywane odstępy widać przed startem. Zastępują mnożnik priorytetów z 5.10. Domyślny: „Jazda”; dawny harmonogram: „Automatyczny”. W Trasie zawsze: prędkość co 3 s, temperatura i napięcie co 20 s, LTFT co 30 s, kody co 5 min.
- **TFT, IDC i moc w profilach:** składnik towarzyszący jest świeży przez 1,3 × swój odstęp (najwyżej 10 s), bo sztywne 3 s ukrywałoby te wartości.
- **Live KKL:** CSV nie zawiera już powtórzonych wartości z wolnych bloków (przy kilku wolnych blokach zapisywał wszystkie, choć nowy był jeden).
- **Alarmy w Live:** kolor i dźwięk, progi w Ustawieniach. Napięcie i korekta paliwa alarmują po 5 s.

## Zmiany w 5.13
- Nazwa CSV zawiera wersję aplikacji, która nagrywała: `RRRR-MM-DD GG-MM-SS v5.13.csv` (także `_surowe.csv`, `_honda.csv`). Zawartość CSV bez zmian, Car Scanner i Logi czytają je jak dotąd; „Otwórz ostatni” rozpoznaje obie nazwy.
- Test „Honda przez ELM”: usunięty komunikat polecający Most Wi-Fi (temat odłożony). Kod mostu bez zmian.

## Zmiany w 5.12 (logi ELM z 28.12)
- **Odniesienie z testu przed jazdą:** gdy trasa startuje z już pracującym silnikiem, program bierze MAP (ciśnienie atmosferyczne) i napięcie akumulatora z testu przy zgaszonym silniku, jeśli był w ciągu 30 min. Zapis w CSV: `Trasa: MAP odniesienia (test przed jazda)`, `Trasa: napiecie przed rozruchem (test)`. Raport podaje źródło (zgaszony silnik / test przed jazdą / Ustawienia), a historia wypełnia „napięcie przed rozruchem”. Napięcie (ATRV) jest czytane tylko przez ELM.
- **Pętla zamknięta:** raport podaje też ECT w chwili pierwszego wejścia w pętlę zamkniętą. Odczyt 0.0 min z 28.12 był prawdziwy: ECU zgłaszało kod 2 od startu przy ECT 22 °C.
- **Bieg jałowy:** raport podaje medianę RPM i MAP, tak samo jak historia. Wcześniej raport pokazywał średnią, a historia medianę.
- **Koniec trasy:** komunikat podaje powód (Dojazd: auto / Stop / koniec pętli odczytu) i dystans liczony tą samą metodą co raport i historia.
- **Historia:** kolumna `uwagi` (np. błąd obliczenia spalania) jest teraz zapisywana. Starszy plik bez tej kolumny dostaje ją przy pierwszym zapisie.
- Komentarz o `Hold` poprawiony (cofanie w czasie działa od 5.11).

## Zmiany w 5.11 (poprawki z audytu 5.10)
- **Historia:** kolumna „napięcie przy pracy” znowu się wypełnia. Błąd był w ponownym użyciu odczytu „ostatniej wartości”, który działał tylko do przodu. Teraz działa też wstecz, więc ten rodzaj błędu nie wróci.
- **Dystans:** raport trasy, historia i spalanie liczą dystans tą samą metodą (z odczytów prędkości, przerwy > 5 s nie są liczone).
- **Ustawienia:** zapis przez plik tymczasowy. Uszkodzony plik nie jest po cichu zastępowany: zostaje kopia `kkl_gui_config.json.bad_…` i komunikat po starcie.
- **Zamknięcie okna w trakcie Trasy:** odczyt końcowy skrócony do ok. 4 s, program czeka (do 25 s), aż CSV się zamknie.
- **Live (ELM):** TFT, IDC i moc tylko ze świeżych składników, jak w Trasie. STFT domyślnie w szybkich PID-ach (stare ustawienia domyślne są przestawiane same, własne listy PID-ów zostają).
- **Dojazd:** kończy się także wtedy, gdy silnik w ogóle nie ruszył (domyślnie po 20 min, „Dojazd i priorytety…”). Taki przejazd nie trafia do historii.
- **Raport trasy:** przerwa na odczyt MAP i kalibrację przepustnicy jest opisana jako „Start (kalibracja)”, a nie jako zerwanie danych (seria `Trasa: kalibracja startowa`).
- **Przyspieszenie przez ELM:** w trakcie rozpędzania czytana prawie tylko prędkość (RPM co 8. zapytanie).
- **Stabilność:** wykresy rysowane przez jeden wątek naraz; ciche błędy zapisywane w logu sesji („pominięty błąd”); osobne blokady dla logu, Live i historii; „Spakuj logi” w tle; kafelki Live zmieniane tylko przy zmianie wartości.
- **Symulator:** „Symulator: silnik zgaszony [s]” w Ustawieniach – przez tyle sekund po połączeniu RPM = 0, MAP = 99 kPa, a pedał jest wciskany co 8 s. Pozwala sprawdzić bez auta odczyt MAP, kalibrację przepustnicy i Dojazd bez rozruchu.
- **Testy do auta (KKL), nowe:**
  - „Trasa protokołem Hondy – stabilność” (czas 5–30 min): czy sesja Hondy wytrzymuje dłuższą jazdę i ile daje odczytów na sekundę. CSV z nazwami „Honda: …” – otwiera się w Logach jak trasa.
  - „Test P3: szybszy OBD2 na KKL”: koniec ramki po długości i przerwa P3 55 / 40 / 25 ms, po 100 zapytań. Ustawienia wracają same. Wynik można włączyć w Ustawieniach → Kabel KKL („koniec ramki po długości”, „P3”). Poniżej 55 ms to mniej niż wymaga norma.
- Porządek: wspólne funkcje dla listy PID-ów i odczytu kodów w Trasie; jeden widok logu Hondy w wykresach; nieużywane zmienne i import usunięte.

## Zmiany w 5.10
- **Dojazd** (karta Trasa → „🚗 Dojazd”, albo skrót do `start.bat --dojazd`): program sam łączy się z adapterem (port / MAC z ostatniego połączenia, ponawia co 6 s), czeka na ECU (zapłon ON), nagrywa trasę i kończy ją, gdy silnik nie pracuje przez 3 min (także gdy ECU milczy albo Bluetooth się rozłączy). Potem sam robi raport, wpis w historii, porównanie i wykresy. Czas końca: „Dojazd i priorytety…”.
- **Priorytety odczytu** („Dojazd i priorytety…”): zaznaczone PID-y są czytane częściej (odstęp × mnożnik, domyślnie 0,5). Bez zaznaczeń harmonogram jest bez zmian. Dotyczy Trasy i Dojazdu.
- **Historia dojazdów** (`logs/historia_tras.csv`, średnik i przecinek dziesiętny – otwiera się w Excelu): jeden wiersz na przejazd: kierunek praca/dom (start przed godziną z ustawień = praca), czas, dystans, spalanie, napięcie przed rozruchem i przy pracy, ECT na starcie, czas do 80 °C, LTFT/STFT/TFT (ciepły, pętla zamknięta), bieg jałowy, MIL, kody. „Dodaj CSV do historii…” przyjmuje też logi Car Scannera.
- **Porównanie**: po Dojeździe i w „Historia dojazdów” – przejazd obok mediany ostatnich N w tym samym kierunku, z oznaczeniem odchyleń (np. spalanie +1 L/100 km, korekty ±3 pp, napięcie przed rozruchem −0,3 V lub < 12,2 V, jałowy ±80 rpm).
- **Test PP 14** (Pojedyncze testy → ELM327): mierzy odstęp między bajtami nadawanymi przez ELM, wylicza jednostkę PP 14 z pomiaru, ustawia odstęp ok. 5,5 ms (norma ISO 9141-2: ≥ 5 ms), mierzy czas odczytu i błędy na 40 zapytaniach. Domyślnie przywraca poprzednią wartość; „Nie” w oknie = zostaw nową, gdy 0 błędów i odstęp ≥ 5 ms. Komendy cofnięcia są w wyniku.
- **Wątki i błędy**: raport, historia i wykresy po trasie liczą się w osobnym wątku (można od razu zacząć nową trasę lub test); nieobsłużone wyjątki z okna i wątków trafiają do logu sesji i na pasek stanu; błąd jednego komunikatu nie zatrzymuje odświeżania okna; zapis historii atomowy (plik tymczasowy + podmiana).
- **Wydajność okna**: linie z kolejki wstawiane paczkami (jedno przewinięcie na okno), limit 80 ms na obsługę kolejki; log sesji zapisywany na dysk najwyżej co 1 s (błędy od razu).
- Symulator ELM: PP 14 w „pamięci” adaptera, czas nadawania zależny od odstępu, gubienie ramek poniżej ok. 4,5 ms.

## Zmiany w 5.9.2
- Spalanie przy hamowaniu silnikiem: status 0103 starszy niż 3 s nie blokuje już odcięcia wg MAP < 22 kPa (logi, wykresy, raport i ekran Trasy). Nieaktualny kod 4 też nie zeruje ani nie wzbogaca spalania. Na CSV 27.12: 7,30 → 7,18 L, próbki z zerowym spalaniem 17,0 → 23,3 % (przeliczenie, bez nowej jazdy).

## Zmiany w 5.9.1
- Trasa: STFT czytane tak często jak sonda B1S1 (co 0,6–1 s). Sonda B1S2 zawsze, co 20–30 s; checkbox „sonda B1S2” = co 5 s.
- Trasa: „Fuel system 2 status” nie jest zapisywany (D16Y7 ma jeden bank).
- Trasa: TFT i IDC (est.) zapisywane tylko ze świeżych odczytów (RPM/MAP ≤ 2 s, STFT ≤ 3 s, IAT ≤ 30 s). Brak świeżego składnika = brak wpisu.
- Ładowanie: gdy ECU nie odpowiada albo RPM < 400, a ELM nadal czyta napięcie, stan = 0 (OFF, bez ładowania), bez oceny HI/LO.
- Wszystkie testy: stan silnika sprawdzany z RPM; gdy odpowiedź na pytanie się nie zgadza, kroki dobierane są do odczytu.
- Podsumowanie testów: kalibracja bez wyniku = „pominięto”, nie „wykonano”. Krótsze komunikaty o pominiętej kalibracji.

## Zmiany w 5.9
- Hamownia drogowa i przyspieszenie: gaz w oknie i próg pełnego gazu w skali 0–100 % (z kalibracji przepustnicy), nie surowej. W CSV zostaje surowy odczyt.
- Live, tryb szybki: do wyboru każda wartość, którą podaje ECU (ELM: 13 PID-ów, KKL: wszystkie adresy Hondy). Czytane i zapisywane są tylko wybrane 1–3, jedna po drugiej, bez przerw.
- Odczyt referencyjny MAP przy zgaszonym silniku (ciśnienie atmosferyczne sesji): na starcie Trasy i w Testy → „Kalibracja: MAP + przepustnica”. Służy do strat pompowania (wydech = odniesienie + 3,7 kPa) i gęstości powietrza w hamowni. Analiza logu bierze odniesienie z odczytów MAP przy zgaszonym silniku w tym logu, a bez nich – z Ustawień.
- Ustawienia: ms, baud, port, masa i wtryskiwacze jako liczby całkowite. Baud i opony wybiera się z listy standardowych wartości.

## Zmiany w 5.8
- Spalanie: bez kodu pętli paliwa (PID 03) odcięcie liczone dopiero przy MAP < 22 kPa (wcześniej 30), więc zimny bieg jałowy powyżej 1300 rpm nie daje już 0 L/h.
- Napięcie z ATRV czytane jedną funkcją; odpowiedź klonu `:.0V` = 10,0 V.
- Honda przez ELM: gdy ELM zrobi nową inicjalizację (BUS INIT) przed kontrolnym 0100, wynik jest „nierozstrzygnięty”, a nie „nie weszło”. Wnioski w obu testach ELM złagodzone.
- Benchmark Hondy: 100 powtórzeń na każdą przerwę; raport podaje liczbę błędów i górną granicę ich odsetka (0/100 = poniżej ok. 3 %).
- Rozpoznanie ECU: bajty 78–7C = 00 96 07 04 04 opisane jako P2E-A010 (wg HondaDiagnosticSuite, niepotwierdzone). Rozstrzyga naklejka 37820-….

## Przepustnica i LTFT (od 5.7)
- W CSV przepustnica jest zawsze w skali PID 0111 (u tego auta ok. 11–92 %), także z protokołu Hondy.
- Do analiz i wykresów program przelicza ją na 0–100 % z kalibracji (Ustawienia → Przepustnica). Kalibracja: Testy → „Kalibracja przepustnicy” albo start Trasy, zawsze przy zgaszonym silniku.
- Przy wykresie przepustnicy jest informacja, gdy zakres w logu nie pasuje do kalibracji.
- „Pole otwarcia” = 1 − cos(kąta) okrągłej tarczy, obrót 90° przyjęty (hipoteza). To geometria, nie przepływ.
- LTFT w CSV tylko z prawdziwych odczytów (rzadko, bo zmienia się powoli). Wykresy i raporty pokazują ostatnią wartość do końca logu.

## Osiągi na drodze
Pusta, płaska droga, zgodnie z limitem prędkości; program obsługuje pasażer. Przejazdy wykrywają się same.
- **Hamownia:** 2. albo 3. bieg, ok. 1800–2000 rpm, gaz do podłogi do ok. 6000 rpm, puść gaz. Powtórz 2–3 razy, najlepiej w obie strony.
- **Przyspieszenie:** zatrzymaj się, poczekaj na „GOTOWE”, ruszaj. Czasy 0–50, 0–100, 60–100 km/h, 100 m i 402 m.
- Wyniki: okno z krzywymi, `hamownia_*.png` i `.csv`, `przyspieszenie_*.png`.
- Dokładność zależy od masy, nachylenia i wiatru. Domyślnie 1150 kg (1052 kg + 90 kg kierowca), opony 185/60 R14 – zmiana w Ustawieniach.

## Wartości szacunkowe
| Wartość | Wzór |
|---|---|
| Powietrze [g/s] | VE × 1,59 × RPM/120 × MAP / (0,287 × (IAT + 273)) |
| Paliwo [g/s] | powietrze / 14,7 × (1 + TFT/100); 12,8 przy pełnym gazie; 0 przy odcięciu |
| Spalanie | L/h = paliwo × 4,83; L/100 km = L/h ÷ km/h × 100 |
| IDC [%] | czas otwarcia wtryskiwacza ÷ czas cyklu = paliwo × 8054 / (4 × cm³/min) |
| Moc z MAP [KM] | (paliwo × 17,2 − tarcie − pompowanie) × 1,36 |
| Moc z rozpędzania [KM] | (masa × δ × a + opory) × v ÷ 735,5 ÷ (1 − straty) |
| Moment [Nm] | KM × 7023,5 / RPM (= moc [W] ÷ obroty [rad/s]) |
| Przepustnica 0–100 [%] | (TPS − min) / (max − min) × 100 |
| Pole otwarcia [%] | (1 − cos(przepustnica × 0,9°)) × 100 |

Założenia modelu mocy: ciśnienie w wydechu = ciśnienie odniesienia + 3,7 kPa (szacunek); gęstość powietrza w oporze z ciśnienia odniesienia (odczyt MAP przy zgaszonym silniku, domyślnie 101,3 kPa). IDC z protokołu Hondy zakłada wtrysk sekwencyjny.

Kalibracja spalania: tankowanie do pełna, trasa z logiem, tankowanie. „Korekta spalania” = litry z dystrybutora ÷ litry z raportu.

## Honda przez ELM
Test „Honda przez ELM: wszystkie warianty” sprawdza 10 sposobów wejścia, w tym taki jak czujnik własny Car Scannera. Dowodem jest odpowiedź `48 6B 10 EF` albo poprawny odczyt.

## Most Wi-Fi: dane Hondy w Car Scannerze
KKL w aucie, komputer i telefon w jednej sieci. Testy → **Most Wi-Fi → Car Scanner**. W Car Scannerze wybierz adapter Wi-Fi oraz adres i port z okna Wyniki (domyślnie 35000).
Program udaje ELM327 i odpowiada danymi z protokołu Hondy. Każdy adres pamięci to czujnik własny `21` + adres, np. ELD: Command `2119`, Formula `77.06-A/2.5371`.
Most działa do kliknięcia Stop i jest otwarty dla urządzeń w tej samej sieci (na hotspocie telefonu – tylko dla urządzeń w tym hotspocie). Kasowanie kodów jest zablokowane.
PID 0101 podaje kontrolkę MIL z bitu Hondy 0x0B.5 (liczba kodów nieznana: 1 przy MIL ON). Tryb 03 zwraca NO DATA, nie „brak kodów”.

## Pliki
| Plik | Zawartość |
|---|---|
| `honda_kline_gui.py` | okno programu |
| `kline_core.py` | K-line, protokół Hondy, symulator |
| `elm_core.py` | ELM327, testy, czujniki, most Wi-Fi |
| `trip_core.py` | trasa i raport |
| `cs_csv.py` | format CSV Car Scannera |
| `ui_theme.py` | wygląd: kolory, motyw, skalowanie |
| `power_calc.py` | moc, spalanie, hamownia |
| `charts.py` | wykresy PNG |
| `bt_scan.py` | skan Bluetooth |

Folder `logs/`: `RRRR-MM-DD GG-MM-SS.csv` (dane), `*_surowe.csv` (surowe odpowiedzi), `raport_pelny_*`, `trasa_raport_*`, `wykresy_*`. „Spakuj logi” tworzy ZIP z ostatnich 36 h razem z bazą danych auta.
