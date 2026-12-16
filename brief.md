---
project: ha-lk-ihc
repo: https://github.com/FrederikLeed/ha-lk-ihc
updated: 2026-10-05
status: active
---

# LK IHC til Home Assistant

Custom integration (domæne `lk_ihc`) til LK IHC-controllere: config flow i stedet for YAML, én enhed
pr. produkt og en hændelses-entitet for hver tast på hver vægkontakt. Bygget fordi Home Assistants
indbyggede `ihc`-integration er på legacy-kvalitetsniveau, ingen vedligeholder har, ingen enheder
opretter og kun mapper udgange og sensorer — så vægkontakterne, der er den mest brugbare trigger i et
IHC-hus, er usynlige.

Bygget oven på Jens Østergaard Nielsens ([dingusdk](https://github.com/dingusdk)) arbejde: `ihcsdk` er hans,
og det samme er den indbyggede `ihc`-integration, som kataloget over produkt-identifikatorer stammer
fra. Han krediteres i README og skal blive ved med at være det.

Dokumentationen (README, denne brief og designhistorien i `docs/`) er på dansk med vilje: LK IHC er
et dansk produkt, og brugerne er det stort set alle. Kode, docstrings og commit-beskeder er engelsk.

## Nuværende tilstand

- v0.9.4: En bruger med en gammel controller (software 2.6.122 fra 2008) fik «Controlleren afviste brugernavn og
  adgangskode», selvom login virkede i IHC Administrator. ihcsdk's `soap_action` returnerer False for ethvert
  HTTP-svar ≠ 200 uden at gemme en exception, så en 404/500 på login lignede en afvist kode. Det svar ligger i
  `connection.last_response`, som ikke nulstilles mellem kald; den ryddes nu før login, og et ikke-200-svar giver
  `IHCBadResponseError` (fejlen `bad_response` i config flow, en advarsel med HTTP-status i loggen). Bemærk også:
  ihcsdk bruger kun Schneider-certifikatet (`ihc3.crt`) til https; de gamle LK-controllere har `ihc.crt` (RSA 1024,
  SHA-1), som et moderne Home Assistant afviser, så `http://` er vejen for dem.
- På HACS' standardliste siden 2026-11-04 (hacs/default#11261, godkendt af frenck). Hans ene
  bemærkning — README'en skal føre med HACS-søgningen, ikke et brugerdefineret repository — er rettet.
- CI efter v0.9.3: `compat/` har tjek, der kun kræver Home Assistant selv (alle moduler importerer,
  og `device_info` bygges for hvert produkt i testprojektet). Jobbet «Newest Home Assistant» kører
  dem på nyeste udgivelse og beta (beta må fejle), ved push og hver mandag, så et brud som 2026.11's
  ses, før nogen opdaterer. Dependabot løfter testpakkens pin, når den udkommer til en ny version.
  Den gamle `device_info`-linje fejler i `compat/` på 2026.11.1; den nye består.
- v0.9.3: Home Assistant 2026.11 gjorde `DeviceInfo` til en dataclass (med dict-adgang for
  bagudkompatibilitet), men uden `|`. `IHCEntity.device_info` flettede `suggested_area` ind med
  `info | {...}`, så alle produkt-entiteter fejlede ved oprettelsen og stod som «unavailable» efter
  opdateringen til 2026.11.0. Bygges nu om med `DeviceInfo(**{**info, ...})`, som virker på begge.
  Testpakken (pytest-homeassistant-custom-component) findes endnu ikke til 2026.11, så CI kører
  stadig mod 2026.9 og fanger ikke den slags; rettelsen er tjekket direkte mod HA 2026.11.0's kode.
- v0.9.2: HACS-reviewet (hacs/default#11261, frenck) fandt én blocker: `IHCController` blev bygget
  på event-loopet, og for en `https://`-adresse læser ihcsdk sin certifikatfil og sætter en
  SSL-kontekst op i konstruktøren — blokerende I/O ved hver opsætning, config flow og reauth.
  Controlleren bygges nu i en executor (`IHCConnection.async_create`). Med i samme udgivelse: #6
  (Jens Østergaard Nielsens navn rettet) og #7 (kopier af samme blok i ét rum navngives efter det,
  de styrer) fra hedegaard1.
- v0.9.1: hassfest begyndte 5/10 at afvise `==`-pins på pakker, HA selv afhænger af (`ihcsdk`,
  `defusedxml`): de skal være `>=`, så de kan følge med HA's egne versioner. Manifestet rettet, og
  `CONFIG_SCHEMA = config_entry_only_config_schema(DOMAIN)` tilføjet, som hassfest advarede om for
  en integration med `async_setup` uden YAML. Fundet af det ugentlige, planlagte hassfest-kørsel —
  det er præcis det, den er til.
- v0.9.0: to PRs mere fra hedegaard1 (#4, #5). (1) Funktionsblokkenes *udgange* (`resource_output`
  i en bloks `outputs`) er binære sensorer på controller-enheden, deaktiverede som flagene — det er
  dem, der siger, hvad logikken har konkluderet, og som intet produkt viser (alarm tilkoblet, kontakt-
  sløjfe åben). 53 på vores anlæg, 143 på hans. Udgange i programmer springes over som enums, og de
  ryddes op som logik-entiteter. (2) Logikken navngives med rummet ("Lysdæmper status – Køkken") og,
  når navnet er delt i rummet, med blokkens navn. Parseren husker nu `block`, `section`
  (`settings`/`outputs`) og `name_shared`. En enum i `settings` er opsætning og starter deaktiveret
  (`mdi:cog`); en i `outputs` er tilstand og er slået til (`mdi:export`). Kendt hul: fire ens blokke
  med katalognavn i samme rum får stadig ens navne — næste skridt er at falde tilbage på det produkt,
  udgangen driver (koblingen i `project.py` kender det). (3) Producent er "Schneider Electric", som
  ejer LK. (4) Knappen hedder "Tilføj IHC-controller" (`config.initiate_flow.user`). (5) CI kører nu
  pytest på hver PR (`.github/workflows/tests.yml`). 91 tests, 96 % dækning.
- v0.8.2: en login, der aldrig nåede controlleren, blev meldt som forkert adgangskode. ihcsdk's
  `soap_action` fanger transportfejl, logger dem og returnerer False — præcis som ved en afvist
  login — og vi oversatte False til `ConfigEntryAuthFailed`, som HA *ikke* prøver igen, men i stedet
  beder om adgangskoden. Set live 24/9: efter en HA-genstart var integrationen død med "refused the
  username or password", indtil den blev genindlæst i hånden. Forskellen ligger i
  `client.connection.last_exception`, som sdk'en sætter ved en transportfejl; er den sat, er det nu
  `IHCConnectError` → `ConfigEntryNotReady`, som HA prøver igen. 87 tests.
- v0.8.1: nyt mærke — et DIN-skinne IHC-modul med terminaler og "LK IHC" på labelen, tegnet som
  vektor i `tools/build_brand.py` efter en raster, ejeren havde lavet. Kun grafik; versionen flyttede
  efter ejerens eget valg, fordi HA læser `brand/` fra den installerede kode, og et nyt ikon ellers
  først ville nå brugerne ved næste rigtige udgivelse. Undtagelsen bekræfter reglen i den globale
  CLAUDE.md: bump aldrig for docs alene uden at ejeren har bedt om det.
- v0.8.0: de første bidrag udefra — tre pull requests fra hedegaard1, afprøvet på et anlæg med
  67 produkter og firmware 3.3.44 ved siden af den indbyggede integration. (1) Tastebevægelser:
  controlleren melder kun ned og op, så `gestures.py` regner `single_press`, `double_press`,
  `long_press`, `short_release` og `long_release` ud af tiden imellem (0,8 s langt tryk, 0,3 s
  dobbelttryk-vindue); `press` kommer stadig straks ved hvert tryk, så intet eksisterende går i
  stykker. Modulet kender ikke Home Assistant og testes med et ur, testen selv flytter; timerne
  planlægges med `async_call_later` og *skal* være markeret `@callback`, ellers kører HA dem i en
  arbejdstråd, hvor entiteten ikke kan skrive sin tilstand. (2) RS485 LED-dæmperens kanaler
  (`rs485_led_dimmer_channel`, `_0x4410`) er produkter med hvert sit dæmpbare lys; modulet selv
  (`_0x4409`) er kun kassen. (3) En enums værdi strippes som dens valgmuligheder — nogle anlæg har
  værdier med et efterhængt mellemrum, som HA afviste. (4) Områder: en IHC-gruppe matches mod et
  område, anlægget allerede har — på navn, på alias eller på id (`slugify`), fordi et omdøbt område
  beholder sit id; ellers oprettede HA `bedroom_2` osv. for hver gruppe. Opslaget sker i
  `device_info`, fordi områderne først kendes, når entiteten er føjet til HA. (5) Værdier skrevet i
  en funktionsbloks *programmer* er konstanter, ikke ressourcer med en tilstand — på deres anlæg
  gav de 420 sensorer ved navn "Enumerator". `parse_logic` springer `programs` over, og
  `_async_remove_stale_logic` fjerner ved opsætning de logik-entiteter (`<serial>-logic-<id>`),
  projektet ikke længere har, og kun dem. Bekræftet på vores eget projekt: `Enumerator` (147471)
  sad i et program og forsvinder; `Konstantlys skal slukke` bliver. 86 tests, 96 % dækning.
- v0.7.0: handlinger, der sætter en ressource på dens nummer — det, den indbyggede `ihc` havde,
  og vi manglede. `actions.py` registrerer seks domæne-handlinger med samme navne og felter som de
  indbyggede services (`set_runtime_value_bool/int/float/timer/time`, `pulse`), så en automatisering
  skrevet til `ihc.` virker ved at skifte domænet. De to sikkerhedsregler holder: skrivebeskyttelsen
  afviser en handling præcis som en entitet, og projektet afgrænser stadig målet — men "kendte id'er"
  er nu *alle* ressourcer i projektfilen (`parse_resource_ids`: produkternes ind/udgange plus alt
  `resource_*`, altså timere, flag, enums, scener), ikke kun dem med en entitet. Det er hele pointen:
  en funktionsbloks timer har ingen entitet, men en handling kan sætte den. Abonnementer laves stadig
  kun pr. entitet; `register()` styrer kun, hvad en kommando må ramme. `_async_command` tager nu
  `*values`, fordi et klokkeslæt er tre tal. Med flere controllere vælger feltet `controller` på
  serienummer; med én udelades det. Registreret i `async_setup`, én gang for domænet.
- v0.6.0: controllerens egne logik-ressourcer er synlige. Ud over et produkts fysiske ind- og udgange
  rummer projektet ressourcer, der kun lever inde i controllerens logik: flag, den sætter og tester,
  og enums, der vælger mellem navngivne tilstande. De var usynlige — et flags tilstand kunne kun
  udledes af, hvad lyset gjorde. Enums er nu diagnostiksensorer på controller-enheden
  (device_class enum, valgmuligheder læst fra den fælles `enum_definition`, ressourcen peger på via
  `typedef`); flag er binære diagnostiksensorer, deaktiverede som standard, fordi et anlæg har mange,
  og de fleste er intern rørføring. Skrivebeskyttet med vilje: et flag eller en enum er input til
  logik, controlleren kører, ihcsdk har ingen enum-sætter, og at skrive én ville række blindt ind i
  den logik. Timere og scener er udeladt — en timer læses som en nedtælling, der næsten altid er nul,
  og en scene har ingen læsbar værdi. Tjekket mod firmwaren: openapi/setValues tilbyder intet, ihcsdk
  mangler, så transporten bliver på ihcsdk (se firmware-noterne). Verificeret live: 2 enums, 15 flag.
- v0.5.0: controllerens egen tilstand er synlig, ikke bare downloadbar. v0.4.0 lagde den i
  diagnostikken, som er en fil, man henter og læser som JSON — ubrugeligt til faktisk at holde øje
  med et anlæg. Nu er det elleve diagnostiksensorer på controller-enheden: antal trådløse enheder,
  hvor mange der har lavt batteri eller ikke er hørt, svageste og stærkeste signal, urafvigelsen,
  tidsserveren, projektrevisionen samt adresse, gateway og navneservere. En sensor, hvis værdi
  controlleren ikke kan levere, oprettes slet ikke, så en ældre controller får færre entiteter frem
  for en række "ukendt". De trådløse tællinger giver ingenting frem for 0, når controlleren ingen
  trådløs tjeneste har, fordi 0 læses som "den hørte ingen", når sandheden er, at den aldrig kunne
  spørge. `clock_offset` fjerner controllerens egen GMT-forskydning og sommertid, før der
  sammenlignes, så den måler øjeblikket og ikke, hvordan controlleren skriver det ned — på den
  levende controller viser den -3369 s, et ur næsten en time bagud med NTP slået til og ikke virkende.
- v0.4.0: det, vi ikke styrer, kan vi stadig læse. `services.py` pakker de SOAP-tjenester ind, som
  ihcsdk lader ligge — AirlinkManagementService, TimeManagerService og konfigurationslæsningerne — og
  diagnostikken rummer nu de trådløse enheder (antal, lavt batteri, ikke hørt, signalstyrker),
  projektrevisionen, controllerens ur og hvordan det holdes, dens porte og om mail er sat op. Alt
  sammen skrivebeskyttet med vilje: det er controllerens egne indstillinger, og at ændre dem hører
  hjemme i IHC Administrator. Intet her er fatalt — en ældre controller svarer kun på nogle af dem, og
  et manglende svar efterlader et felt som None frem for at fejle opsætningen. Verificeret mod den
  levende controller: 27 trådløse enheder, ingen lave, ingen uhørte. `getBatteryLevel` og
  SD-kort-kaldene returnerer intet på hw 6.1; batteriflaget kommer fra enhedslisten i stedet.
- v0.3.0: anlæggets egen logik læses, så en entitet kan sige, hvad der ellers flytter den.
  Projektfilen rummer funktionsblokke (en vægkontakt, der kipper et relæ, en PIR, der tænder en
  lampe) og de links, der kobler dem til produkter; linkene følges én gang ved opsætningen, og hvert
  produkt får at vide, hvilke produkter der når det, og gennem hvilken blok. Entiteterne fik
  `ihc_controlled_by` og `ihc_function_block`, diagnostikken fik `function_blocks` og
  `products_with_wiring`. Et link er to halvdele, der navngiver hinanden, og begge sidder inde i det
  produkt eller den blok, de hører til, så koblingen læses ved at spørge, hvem der ejer hver halvdel —
  at matche på `link1`-attributten finder intet, hvilket var det, der først fik logikken til at se
  ukoblet ud. Verificeret mod det levende anlæg på 38 produkter: 17 blokke, 22 produkter med sporet
  kobling.
- v0.2.1: continuous integration, så repositoriet kan indsendes til HACS' standardliste.
  `.github/workflows/` kører HACS Action og hassfest ved push, ved pull requests og ugentligt, hvilket
  HACS kræver, før den accepterer et repository som standard. `requirements_test.txt` fik
  integrationens egne manifest-krav (`ihcsdk`, `defusedxml`): Home Assistant installerer dem ved
  kørsel, men pytest importerer pakken direkte, så et frisk klon slet ikke kunne indsamle testene.
  Intet i integrationens adfærd ændrede sig; versionen flyttede kun, fordi HACS vil have en udgivelse
  oprettet, efter at actions er grønne, og dette repository har én kendt installation.
- v0.2.0: enheder, der læses som produkter og ikke varenumre. `model` er katalognavnet
  ("Dataline wall switch, 2 keys"), `model_id` er IHC-identifikatoren, og entiteterne bærer et ikon,
  hvor Home Assistant ingen god standard har (taster, relæer, stikudtag). Diagnostikken rapporterer
  identifikatorer frem for modelnavne, fordi et ukendt produkt får sit navn fra ejerens egen
  projektfil.
- v0.1.2. Mærke-grafik og README-diagrammet genereres af `tools/build_brand.py` (én tegning, SVG plus
  de PNG-størrelser, Home Assistant serverer fra `brand/`, lyst og mørkt diagram, `--check`-tilstand).
  v0.1.1 gjorde afviste kommandoer til ServiceValidationError med oversatte beskeder.
- v0.1.0, første virkende version. 46 tests, 97 % dækning, ruff og hassfest rene lokalt.
- Platforme: lys (tænd/sluk og dæmpbar), kontakt, binær sensor (PIR, magnet, røg, vand, skumring),
  sensor (temperatur), hændelse (taster på vægkontakter, udløser `press`).
- Tørkørsel mod et rigtigt anlæg på 38 produkter: 38 enheder, 63 entiteter (38 taster, 10 lys,
  12 kontakter, 3 binære sensorer), alle produkter genkendt, 11 områder foreslået ud fra
  IHC-grupperne.

## Centrale beslutninger

- **Separat domæne, ikke en erstatning.** `lk_ihc` kører ved siden af den indbyggede
  `ihc`-integration, så et hus i drift bliver ved med at virke, mens den nye sammenlignes med den. En
  custom component med domænet `ihc` ville have skygget for den indbyggede uden varsel — det modsatte
  af sikkert.
- **Skrivebeskyttet som standard.** En ny opsætning sender aldrig en kommando, før indstillingen slås
  fra. Skrivning afvises også for enhver ressource, der ikke findes i controllerens eget projekt.
- **HTTP-timeouts sætter vi selv.** ihcsdk poster uden timeout, og et executor-job kan ikke afbrydes,
  når det først kører, så `apply_http_timeout` pakker sdk-sessionens `post` ind. Uden den ville en
  controller, der holder op med at svare midt i en forespørgsel, holde en Home Assistant-arbejdstråd
  fanget.
- **Kataloget er data, ikke kode.** `catalog.py` mapper produkt-identifikator til rolle; ukendte
  produkter får stadig kontakter for udgange og deaktiverede binære sensorer for indgange, så intet
  går tabt i stilhed.
- **Projektfilen kommer aldrig i repoet.** Den er et kort over nogens hus. `.gitignore` blokerer
  `*.xml` uden for `tests/fixtures/`, og testene bruger et opdigtet anlæg.
- **Transporten bliver på ihcsdk.** Firmwaren afslørede en `openapi`-tjeneste, der lignede et renere
  fundament; testet mod den levende controller tilbød den intet, ihcsdk mangler. Et sundt, afprøvet
  bibliotek byttes ikke ud med egen kode for ingenting — slet ikke på det, der styrer lyset. Se
  `docs/how-we-got-here.md`.

## Faldgruber fundet undervejs

- `DeviceInfo(via_device=...)` er udfaset i 2026.9: giv `via_device_id` med controller-enhedens
  registry-id, hvilket betyder, at den enhed skal oprettes, før platformene sættes i gang.
- `device_registry.async_get_device(identifiers=...)` er også udfaset;
  `async_get_device_by_identifier(identifier, config_entry_id)` er erstatningen.
- Entitets-id'er bliver `<område>_<enhed>_<entitet>`, fordi enheden bærer `suggested_area`.
- Den første værdi, et abonnement leverer, er den nuværende, så en hændelses-entitet skal ignorere
  den — ellers ligner en tast, der tilfældigvis holdes nede ved opstart, et tryk.
- HA's history-API sætter `end_time` til start + 1 døgn som standard. En forespørgsel "7 dage tilbage"
  uden `end_time` giver altså kun det ene døgn for 7 dage siden — nemt at fejllæse som "ingen data".
- Et `pkill -f` med et mønster, der matcher ens egen shell-kommando, dræber shellen selv (exit 144).
- Frontendens `hassTokens` skal seedes med `add_init_script`, ikke `localStorage.setItem` efter
  navigation — ellers racer man mod frontendens egen bootstrap og lander på `/auth/authorize`.

## Næste

- Tiderne for langt tryk og dobbelttryk som indstillinger (i dag faste 0,8 s / 0,3 s).
- Delte navne på logik: fald tilbage på det produkt, en bloks udgang driver, når også blokkens navn er delt.
- `_0x2103`: kataloget siger "Dataline wall switch, 1 key", IHC Viewer siger "Button, 6 keys" — tjek mod kilden.
- Overvej at flytte RF-sensorernes rå SOAP (`services.py`) over på ihcsdk-sessionen, hvis ihcsdk får
  AirlinkManagementService — indtil da er den rå klient bevidst.
