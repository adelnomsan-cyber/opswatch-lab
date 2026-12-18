# OpsWatch – deutsche Zusammenfassung

OpsWatch ist ein lokales Monitoring-Labor für zwei Demo-Dienste. Ein Collector in
Python prüft ausschließlich fest hinterlegte interne Endpunkte, schreibt jede
Prüfung mit Antwortzeit und Fehlerklasse in eine SQLite-Datenbank, öffnet nach
drei aufeinanderfolgenden Fehlschlägen einen Vorfall und schließt ihn nach zwei
aufeinanderfolgenden erfolgreichen Prüfungen wieder. Prometheus sammelt die
Messwerte, Grafana zeigt ein vorkonfiguriertes Dashboard, Alertmanager schickt
Alarme an einen lokalen Empfänger.

**Stand:** gebaut, getestet und dokumentiert. Der Ausfall eines Demo-Dienstes
wurde in einem kontrollierten Drill durchgeführt: ein Vorfall wurde nach drei
Fehlschlägen eröffnet und nach zwei Erfolgen geschlossen, die Auflösungszeit lag
bei etwa 31 Sekunden. Die Ausgabe des Drills und die Screenshots liegen im
Repository (`docs/test-report.md`, `screenshots/`).

**Kein öffentlicher Betrieb.** Das Labor läuft nur lokal (`127.0.0.1`); es gibt
bewusst keine gehostete Demo, weil ein Überwachungswerkzeug, das fremde Hosts
aus dem Internet prüft, ein Sicherheitsproblem wäre. Die Projektdokumentation
mit Architektur, Screenshots und Anleitung liegt als GitHub-Pages-Seite vor.

**Schnellstart:** `make env`, dann `make up`, Dashboard unter
<http://127.0.0.1:8080>. Weitere Befehle: `make status`, `make incidents`,
`make drill`, `make backup`.

**Grenzen:** Die angezeigte Verfügbarkeit ist Prüf-Verfügbarkeit, keine
vertragliche Uptime. Es gibt einen Collector und einen Schreiber; fällt er aus,
fehlen für diesen Zeitraum Prüfungen und Vorfälle. TLS und Authentifizierung vor
Grafana fehlen und sind für den lokalen Betrieb nicht vorgesehen.

**Stack:** Linux, Bash, Docker Compose, Python-Collector, SQLite, Prometheus,
Grafana, Alertmanager, Nginx, pytest, GitHub Actions.

---

## Für Lebenslauf und Anschreiben

OpsWatch ist ein Portfolio-Projekt aus dem Bereich Systemintegration: ein
lokales Monitoring-Labor für kleine IT-Umgebungen, gebaut mit Docker Compose,
Prometheus, Grafana und Alertmanager. Ein Collector in Python prüft
ausschließlich fest hinterlegte interne Endpunkte in privaten Netzen und misst
Verfügbarkeit und Antwortzeit. Aus den Messwerten entstehen Vorfälle: nach drei
aufeinanderfolgenden fehlgeschlagenen Prüfungen wird einer eröffnet, nach zwei
aufeinanderfolgenden erfolgreichen wieder geschlossen. Das Projekt zeigt, wie
Netzwerkaufbau, Überwachung und Störungsbearbeitung ineinandergreifen, ohne
fremde Systeme zu berühren.

## README-Überblick

**Zweck:** OpsWatch bildet den Betrieb kleiner Dienste in einer abgeschotteten
Laborumgebung nach. Zwei Demo-Dienste werden regelmäßig geprüft; fällt einer aus,
wird das sichtbar, bevor es jemand meldet.

**Was das Projekt zeigt:** Netzwerksegmentierung in Docker Compose (zwei interne
Netze, keine ausgehende Verbindung), zyklische Prüfungen mit Zeitlimit und
begrenzter Fehlerklassifizierung, Messwerte in Prometheus mit vorkonfiguriertem
Grafana-Dashboard, Vorfalllogik mit klaren Schwellwerten, Alarmierung über einen
lokalen Empfänger sowie einen simulierten Ausfall eines Demo-Dienstes samt
Wiederherstellung und Sicherung des Vorfallverlaufs. Dazu kommen Tests für die
Zustandslogik, die Ziel-Allowlist und die Infrastruktur-Regeln.

**Stack:** Linux, Bash, Docker Compose, Python-Collector, SQLite, Prometheus,
Grafana, Alertmanager, Nginx, pytest, GitHub Actions.

## Ausbildungsrichtung

OpsWatch stützt die Bewerbung auf die Fachrichtung Systemintegration des
Ausbildungsberufs Fachinformatiker/in, weil Netzwerkkonfiguration,
Verfügbarkeitsüberwachung, Störungsbearbeitung und Wiederherstellung darin
zusammenlaufen.

## Hinweis zur Entstehung

Die Texte oben beschreiben das Repository, nicht eine allein erbrachte Leistung.
Umsetzung, Tests und Dokumentation sind mit KI-Unterstützung entstanden. Ein Satz
zum eigenen Beitrag gehört deshalb erst in eine Bewerbung, wenn er den eigenen
Anteil konkret und wahrheitsgemäß benennt (zum Beispiel: Aufbau der
Netzsegmentierung, Durchführung des Ausfall-Drills, Anpassung der
Alarmschwellen). Messwerte und Laufzeiten in diesem Dokument stammen aus dem
aufgezeichneten Drill im Repository und sind dort nachprüfbar.
