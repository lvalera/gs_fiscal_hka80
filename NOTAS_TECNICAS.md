# Impresora fiscal HKA80 — notas técnicas (módulo Odoo + pasarela)

Análisis del 2026-12-01. Cubre dos piezas que trabajan juntas:

| Pieza | Ruta | Repo |
|---|---|---|
| Módulo Odoo `gs_fiscal_hka80` | `C:\Desarrollo\15Odoo\server\odoo\addons\gs_fiscal_hka80` | `github.com/lvalera/gs_fiscal_hka80` (rama main, 2 commits viejos) |
| Pasarela "FiscalHKA80" (Python, escritorio) | `C:\Desarrollo\15Odoo\ProyectoFiscalHKA80` | `github.com/lvalera/ProyectoFiscalHKA80` (rama main, 2 commits viejos) |

Manual oficial del protocolo: `ProyectoFiscalHKA80\documentos\[VE]Manual_de_Protocolos_y_Comandos_Venezuela_V0805R00.pdf`
(The Factory HKA, v8.5.0, 23/08/2022). Para leerlo: `pdftotext -layout` (Git Bash) y `iconv -f latin1 -t utf-8`.

## 1. Arquitectura

```
Odoo (servidor)                     PC de caja (Windows)                         Impresora
account.move ── HTTP POST JSON ──▶  FiscalHKA80.exe                              HKA80 (serial
botón "Enviar a      :5000          ├─ GUI Flet (gui_flet.py)                    RS232/USB-COM)
Impresora Fiscal"                   ├─ Flask en hilo (web_server.py) ─┐
                                    ├─ commands.py  (secuencias)  ◀───┘
                                    └─ communication.py (tramas STX/ETX/LRC) ──▶ 9600 8E1
```

- Odoo es el **cliente**: hace `requests.post` desde el servidor de Odoo hacia la URL de la PC de caja.
  La PC de caja debe ser alcanzable desde el servidor (en Inhogar, misma LAN).
- La pasarela solo abre el servidor HTTP **después** de conectar la impresora y validar la licencia.
- Sin cola ni persistencia: cada petición se imprime en línea, protegida por un `threading.Lock`.

## 2. Contrato HTTP (lo que hay hoy)

URL base: campo `res.company.fiscal_printer_spooler_url` (se normaliza a `esquema://host:puerto/`,
cualquier path se descarta). Puerto fijo 5000 en la pasarela, escucha en `0.0.0.0`, **sin autenticación**.

| Endpoint | Método | Cuerpo | Respuesta OK | Errores |
|---|---|---|---|---|
| `/status` | GET | — | `{"status":"success","data":"<texto STS1/STS2>"}` | 503 si no hay impresora |
| `/invoice` | POST | `{customer_data:{name,rif}, items:[{desc,qty,price,tax_rate}]}` | 200 `{"status":"success","message":...}` | 400 JSON inválido, 500 error, 503 sin impresora |
| `/credit_note` | POST | igual + `affected_doc:{number,date "DD-MM-AAAA",serial}` | 200 | ídem |

- `tax_rate` es un **texto**: `"Exento (E)"`, `"Tasa General (G)"`, `"Tasa Reducida (R)"`, `"Tasa Adicional (A)"`, `"Percibido (P)"`.
- `price` = precio unitario **sin IVA** (la impresora debe estar programada "tasa excluida").
- No hay endpoints para Reporte X/Z, S1, S2, reimpresión, anulación ni nota de débito (solo en la GUI).

**Desde 2026-12-01 (pasarela con `emitir_documento`, módulo 15.0.1.1.0)** — compatible con la versión anterior:
- Petición: campo opcional `ref` (`<base>:account.move:<id>[:<intento>]`). Si esa ref ya se imprimió con
  éxito, la pasarela **no reimprime**: devuelve el resultado guardado con `"duplicado": true`
  (registro en `documentos_emitidos.json` junto al exe, últimos 5000).
- Respuesta OK: `{"status":"success","message","data":{tipo, numero_fiscal, numero_confirmado, serial,
  fecha, hora},"duplicado"}`. Error: HTTP 500 `{"status":"error","message"}`.
- `numero_fiscal` sale de S1 tras el cierre; `numero_confirmado` = el contador subió exactamente en 1
  respecto al S1 leído antes de abrir el documento.
- `/status` agrega `estado`, `error` y `lista` (bool).
- Odoo espera hasta 180 s (`FISCAL_TIMEOUT`); la pasarela espera hasta 90 s a que la impresora quede en espera tras el cierre.

## 3. Módulo Odoo `gs_fiscal_hka80` (v15.0.1.0.0, LGPL-3, depende de `account`, `web`)

| Archivo | Qué hace |
|---|---|
| `models/res_company.py` | Campos `fiscal_printer_spooler_url` y `fiscal_printer_serial` (pestaña "Impresora Fiscal" en la compañía) |
| `models/fiscal_printer_service.py` | AbstractModel `fiscal.printer.service`: normaliza URL, mapa de endpoints, `_http_request`, `get_printer_status` |
| `models/account_move.py` | `action_send_to_fiscal_printer()`: arma el JSON y hace el POST (timeout 60 s) |
| `views/account_move_view.xml` | Botón en el header de **todo** `account.move` publicado |
| `wizards/wizard_printer_status.py` | Asistente "Consultar Estatus" (GET /status) |
| `wizards/wizard_report_z.py` | Asistente "Reporte Z": **placeholder**, no hace nada |
| `views/menuitems.xml` | Menú raíz "Fiscal HKA80" (`noupdate="1"`: los cambios de menú no se aplican al actualizar) |
| `models/account_move.zip` | Basura: copia de la versión vieja de `account_move.py`. Borrar |

Cómo arma la factura (`account_move.py`):
- `customer_data.name` = `partner_id.name`; `rif` = `partner_id.vat` o `"N/A"` (no usa el RIF de gs_ve_base).
- Recorre `invoice_line_ids` con `product_id` (las líneas **sin producto se omiten** aunque tengan precio).
- `price` = `price_subtotal / quantity` (incluye el descuento de la línea, en la **moneda de la factura**).
- Impuesto: solo mira `tax_ids[0].amount`; >0 → "Tasa General (G)", si no → "Exento (E)".
- NC: exige `reversed_entry_id`; `affected_doc.number` = `reversed_entry_id.name` (nº **interno** de Odoo,
  p. ej. `INV/2026/17055`), `date` = fecha de la factura original, `serial` = campo de la compañía.
- Si responde 200: `message_post` "Factura/Nota de Crédito enviada a la impresora fiscal exitosamente."
  Ese mensaje del chatter es **el único rastro** de que se imprimió.

Estado git: el repo solo tiene la versión inicial (sin NC, sin servicio, sin asistentes). Todo lo
demás está modificado o sin seguimiento (`fiscal_printer_service.py`, `wizards/`, `security/`, `static/`,
`menuitems.xml`, vistas de asistentes). Hacer commit de esto antes de tocarlo.

## 4. Pasarela `ProyectoFiscalHKA80`

| Archivo | Qué hace |
|---|---|
| `main.py` | Arranca la GUI Flet (`ft.app(target=gui_flet.main)`) |
| `gui_flet.py` | GUI actual: Conexión (puerto COM, conectar, STS, S5), Reportes (X, datos X, Z con confirmación, reimprimir Z), Documentos (factura y NC manuales), Mantenimiento (imprimir programación, S1, lista de seriales) |
| `gui.py` | GUI vieja en Tkinter. **No se usa** |
| `communication.py` | `FiscalPrinter`: abre el COM (9600, paridad par, 8, 1, timeout 2 s), arma tramas `STX+DATA+ETX+LRC`, ENQ para STS1/STS2 |
| `commands.py` | Secuencias: factura, NC, X, Z, reimpresión Z, S1, S5, programación, mapas STS1/STS2 |
| `models.py` | Dataclasses `ReportXData` (U0X), `S5PrinterData`, `S1PrinterData` (vacía) |
| `web_server.py` | Flask: `/status`, `/invoice`, `/credit_note` |
| `security.py` | Licencia Fernet: `license.key` = serial cifrado con una clave maestra fija en el código |
| `generador_licencia.py` | GUI Flet para generar `license.key` (se compila aparte como `GeneradorLicenciasHKA.exe`) |
| `config.py` | Parámetros serial + `allowed_serials.json` (lista de seriales para el desplegable de NC) |
| `test_web.py` | Script de prueba que hace POST a una IP fija |
| `*.spec` | PyInstaller: `FiscalHKA80.spec` (el vigente, onefile, sin consola), `GeneradorLicenciasHKA.spec`; `main.spec` y `ProyectoFiscalHKA80.spec` son builds viejos |

Entorno: `.venv` (Python 3.13.1) con flet 0.28.3, Flask 3.1.1, pyserial 3.5, cryptography, PyInstaller.
Hay además `venv` y `.venv-1` (viejos). No hay `requirements.txt`. En git están versionados `__pycache__`
y `dist/main.exe`; `gui_flet.py`, `security.py`, `generador_licencia.py`, los `.spec` y los exe nuevos
están **sin seguimiento**. No hay `.gitignore` útil.

Compilar (desde `ProyectoFiscalHKA80`): `.venv\Scripts\pyinstaller FiscalHKA80.spec` → `dist\FiscalHKA80.exe`.
El exe busca `license.key` y `allowed_serials.json` en el **directorio de trabajo** (rutas relativas).

### Licencia
Al conectar: comando `S1`, se busca el serial con la regex `\b[A-Z][A-Z0-9]{9}\b` (p. ej. `Z7C7043207`)
y se compara con el serial descifrado de `license.key`. La clave maestra está en `clave_maestra.py`
(**no versionado**, en `.gitignore`; plantilla `clave_maestra.ejemplo.py`); `security.py` la importa.
Si se pierde ese archivo, las licencias entregadas dejan de validar: guardar copia fuera de la PC.
⚠️ PyInstaller la mete en el exe del cliente: quien lo descompile puede generar licencias.

## 5. Protocolo HKA80 (resumen del manual, lo que necesitamos)

- Serial 9600 bps, 8 bits, paridad par, 1 stop. Trama: `STX(0x02) DATA ETX(0x03) LRC`; LRC = XOR de DATA y ETX.
- Respuestas: `ACK 0x06` (aceptado), `NAK 0x15` (rechazado / LRC malo); si está ocupada **no responde nada**.
- `ENQ 0x05` → `STX STS1 STS2 ETX LRC`. En espera: STS1 `0x40` (entrenamiento) / `0x60` (fiscal).
  `0x61`/`0x41` = documento fiscal abierto. STS2 `0x40` = sin error; `0x41` sin papel; `0x60` error fiscal.
- Modelo: `SV` → `Z7C` = HKA80. El serial del HKA80 empieza por `Z7C`.
- **Factura**: `iR*<RIF>`, `iS*<razón social>` (40 caracteres c/u), líneas `i01..i09` adicionales, ítems
  `<tasa><precio 10><cantidad 8><descripción ≤127>`; tasa: `' '` exento, `!` general, `"` reducida, `#` adicional,
  `$` percibido. Comentario `@texto`. Descuento `p-`/`q-`, corrección `k`, subtotal `3`.
- **NC**: obligatorios `iF*<nº factura afectada>`, `iD*<fecha>` (el manual muestra `23/06/2022`; el código
  manda `DD-MM-AA`: verificar con la impresora), `iI*<serial de la impresora que emitió la factura>`;
  ítems `d0..d4` + precio + cantidad + descripción.
- **Formato de montos** depende del **Flag 21**: con `00` precio = 8 enteros + 2 decimales (10 dígitos),
  cantidad = 5+3 (8 dígitos). El código asume Flag 21 = 00. (Con 11 el HKA80 usa 10 enteros + 0 decimales.)
- **Pagos/cierre**: `1` + medio (01-24) = pago directo (`101` = Efectivo 1). `2`+medio+monto = pago parcial.
  Medios 20-24 = divisas, solo con **Flag 50 = 01** (IGTF 3 % calculado por la impresora), y entonces el
  cierre con **`199` es obligatorio**. Comando `7` = anular el documento en curso (si ya hubo pagos parciales no anula).
- **S1** (HKA80, 129 car.): nº última factura (8), facturas del día, última ND, última NC (8), último DNF,
  contador Z, RIF, **nº de registro (serial)**, hora y fecha. → Sirve para obtener el **nº fiscal** justo
  después de cerrar el documento.
- **S2**: subtotal/impuesto/monto a pagar del documento en curso (para cuadrar redondeos antes de cerrar).
- **S3**: tasas programadas. **S5**: RIF, serial, memoria de auditoría.
- Reportes: `I0X` imprime X, `I0Z` imprime Z, `U0X`/`U0Z` extraen datos; `RZ`+7+7 dígitos reimprime Z por número.
- Lectura en bloques (`STX…ETB`, PC manda ACK por bloque, termina en `EOT`) para extracciones de memoria.
- Recomendación del manual: un solo hilo sincronizado; consultar ENQ hasta "en espera" antes de mandar comandos.

## 6. Datos de uso real en Inhogar (consultado 2026-12-01)

- El botón se usa a diario: ~5.400 mensajes "enviada a la impresora fiscal" en el chatter.
- Las facturas fiscales se emiten en **VEF** (Bs.) — las de USD no se imprimen; el módulo manda el precio en
  la moneda de la factura **sin convertir ni validar**. Si alguien manda una factura en USD, saldría en "Bs" con montos en USD.
- Hay facturas enviadas **dos veces** (en los últimos 200 envíos: INV/2026/17178, INV/2026/17135, INV/2026/16999).
  Nada impide reenviar.

## 6g. ACLAS PP9-Plus e impresoras lentas (pasarela 2.2.0, 2026-12-02)

Primer cliente con otra marca (MATIONE, ACLAS PP9-Plus, serial ZZP…): mismo protocolo HKA (S1 con separadores \n igual
que HKA80, mismos precios/cantidades, tasas 16/8/31). Diferencia: es LENTA. Mientras imprime no contesta (ni al ENQ),
el ACK del cierre (101) y de I0X llega después de 3 s (a veces con retraso, delante de la siguiente respuesta), y
durante un reporte queda en 0x62 (+ STS2 0x42) unos 40 s. Cambios: `FiscalPrinter.es_lento` (1xx, 7, I…, R…, D → 60 s),
cierre sin respuesta → `_esperar_cierre` + S1 (si el contador subió en 1, emitido), 0x62 → esperar (no anular),
reporte sin ACK pero imprimiendo → aceptado, ACK atrasado descartado en consultas S/U, S3 formato PP9.
Simulador `lento=True` reproduce el log. Pendiente: probar en el cliente; la factura MATIONE:account.move:40815 salió
impresa (Nº 00000002) pero Odoo no la marcó (antes de 2.2.0).

## 6f. Caracteres especiales (pasarela 2.1.1, 2026-12-02)

`commands._texto` traduce antes de quitar tildes: fracciones (½ → 1/2; pegadas a un número con espacio:
4½ → 4 1/2), comillas y pulgadas tipográficas (” ″ « » → ", ’ ′ → '), grados y ordinales (° º → o, ª → a), guiones,
× → x, € → EUR, ® ©, ¿ ¡ se quitan; repara mojibake de importaciones ("NÂ°1" → "N°1", "Ã±" → ñ). Antes todo
lo no ASCII se volvía espacio ("½" → "1 2"). Pendiente en Odoo: corregir nombres de producto dañados ("NÂ°", "NÂº").

## 6e. Serial transparente (módulo 15.0.1.3.0, pasarela 2.1.0, 2026-12-01)

Pedido de Leonardo: varios clientes y, en Inhogar, una impresora principal y otra de emergencia; el
usuario no debe tener que manejar seriales.
- Cada factura/NC guarda `gs_fiscal_serial` (lo devuelve la pasarela; si S1 no se interpreta, se usa
  `commands.serial_conectado`, la lectura por patrón que ya funcionaba con la licencia).
- NC: `iI*` = serial de la factura original → si no tiene (impresa antes), `res.company.fiscal_printer_serial`
  ("Serial para facturas antiguas (opcional)") → si está vacío, la pasarela pone el de la impresora conectada.
- Reimpresión: Odoo envía el serial de la factura; la pasarela rechaza la copia si la conectada es otra
  ("Conecte la impresora X"), porque cada máquina tiene su propia numeración (RF 1326 en otra impresora
  sería otro documento). El asistente manual tiene el serial opcional (vacío = sin verificar).
- `/status` devuelve `serial`; "Consultar Estatus" muestra "Impresora: Z7C…".
- No contempla dos impresoras trabajando a la vez en cajas distintas (la URL es una por compañía); para eso
  haría falta URL por diario o por caja.

## 6d. Pasarela 2.0.0: interfaz nueva, instalador, sin licencia (2026-12-01)

- **Sin licencia** (pedido de Leonardo para simplificar la instalación a clientes): se eliminaron
  `security.py`, el generador y la lista de seriales. `clave_maestra.py` y los `license.key` siguen en el
  disco (fuera de git) por si se retoma. Se borraron también `gui.py` (Tkinter) y los `.spec` viejos.
- **Datos**: empaquetada escribe en `%ProgramData%\GrupoSystematrix\PasarelaFiscalHKA80`
  (`configuracion.json`, `documentos_emitidos.json`, `fiscal_hka80.log`); en desarrollo, en la carpeta del proyecto.
  `configuracion.json`: `puerto_com`, `puerto_http` (5000), `conectar_al_iniciar`, `impresora` (datos detectados).
- **Detección** (`deteccion.py`): prueba los COM con ENQ (sin imprimir), lee S1 (serial, RIF, contadores,
  fecha), modelo por prefijo del serial (Z7C = HKA80) y tasas con S3. Al abrir: puerto guardado; si no
  responde, busca en todos. Avisa si el serial cambió respecto a la última conexión.
- **Interfaz** (`gui_flet.py`, colores de marca): Inicio (impresora + "Conexión con Odoo" con la URL a
  copiar, IP de red local primero), Reportes, Emisión manual, Configuración (puerto, puerto HTTP,
  autoconexión, diagnóstico), Registro. Pide confirmar al cerrar (Odoo no imprime con la pasarela cerrada).
  Una sola copia por equipo (mutex `Global\PasarelaFiscalHKA80`).
- **Simulador**: `--simulador` (o `HKA80_SIMULADOR=1`) agrega el puerto "SIMULADOR"; fuera de ese modo
  `abrir_impresora("SIMULADOR")` falla a propósito (una configuración vieja no puede "imprimir" en falso).
  `HKA80_VISTA=n` abre en la sección n (solo para capturas).
- **Compilación e instalador**: `instalador\construir.ps1` (pruebas → PyInstaller modo carpeta
  `PasarelaFiscalHKA80.spec` → Inno Setup `instalador\pasarela.iss`) → `instalador\salida\
  PasarelaFiscalHKA80_Setup_<ver>.exe` (~45 MB). Instala en Program Files, regla de firewall por programa
  solo red local, inicio con Windows (opcional, marcado), cierra la pasarela al actualizar. Guía del
  técnico: `instalador\LEEME.md`. Usar `python -m PyInstaller` (el `pyinstaller.exe` del .venv está roto).
- **2.0.1**: el servicio HTTP arranca siempre al abrir (aunque no haya impresora) y responde 503 con
  "la pasarela está abierta, pero la impresora fiscal no está conectada…"; Odoo (15.0.1.2.1) muestra ese
  mensaje y distingue la pasarela cerrada / URL errónea.
- **Instalado y verificado en la PC de desarrollo** (2026-12-01, 2.0.0 y actualización a 2.0.1): Program
  Files, ProgramData con permisos de usuarios, regla de firewall por programa (LocalSubnet), accesos
  directos, entrada de desinstalación, servicio en el 5000 sin impresora. **Pendiente**: probar con la
  impresora real (formato real de S1/S3, tiempos) y la desinstalación.

## 6c. Reportes X/Z y reimpresión (15.0.1.2.0, 2026-12-01)

Pasarela:
- `POST /report {"tipo": "X"|"Z", "confirmar": true}` (Z exige `confirmar`) → `data.contador_z` (de S1).
- `POST /reprint {"tipo": "factura"|"nota_credito"|"z"|"x", "desde", "hasta"?}` → comandos `RF`/`RC`/`RZ`/`RX`
  + 7 + 7 dígitos (manual, Tabla 39). Es una **copia** de la memoria de auditoría, no un documento fiscal
  nuevo. Máximo 50 por vez. Número inexistente → NAK de la impresora.
- `commands.imprimir_reporte` / `reimprimir_documentos` (vía `_operacion`: revisa estado, anula documento
  abierto, espera hasta 180 s a que termine). `/status` agrega `ultima_z` y `ultima_factura`.
- GUI, pestaña Reportes: "Reimpresión de Facturas y Notas de Crédito (copia)".

Odoo:
- Menú Fiscal HKA80 (icono propio, grupo Facturación): Operaciones > Consultar Estatus, Reimprimir documento;
  Reportes > Reporte X, Reporte Z (cierre diario); Configuración (solo administradores).
- Grupo **"Cierre diario (Reporte Z)"** (`gs_fiscal_hka80.group_fiscal_reporte_z`, categoría "Impresora
  fiscal"): solo sus miembros ven y pueden emitir el Z; al instalar se asigna al usuario admin. El asistente
  exige además marcar la confirmación.
- Botón "Reimprimir copia fiscal" en facturas/NC con nº fiscal (abre el asistente con el número y deja
  constancia en el chatter). Asistentes accesibles a `account.group_account_invoice`.
- `fiscal.printer.service.print_report` / `reprint` (timeout 240 s); si la pasarela es vieja (404) pide actualizar el exe.
- Migración 15.0.1.2.0: quita `noupdate` de los menús (antes no se actualizaban).
- Icono: `static/description/icon.png` (256 px, misma línea que gs_backup y gs_tablero_financiero).

## 6b. Cambios del 2026-12-01 (críticos)

Pasarela (`commands.emitir_documento`, `communication.py`, `web_server.py`):
- Lectura de respuesta sin esperar el timeout (1 byte; si es STX, hasta ETX+LRC, valida LRC).
- Antes de abrir: ENQ; si hay un documento abierto lo anula (7); bloquea si falta papel / error fiscal.
- Valida y arma todos los comandos antes de enviar nada; cualquier NAK o silencio → anula (7).
- Textos a ASCII sin tildes (ñ→n), sin saltos, recortados (RIF/nombre 40, descripción 127).
- Redondeo con Decimal (no truncado); rechaza negativos, cero y montos fuera de rango.
- S1 antes/después → nº fiscal; `parse_s1` acepta separadores `\n` o ancho fijo (⚠️ formato real por
  confirmar con la impresora: si no se reconoce, el documento queda impreso "sin número" y se loguea S1).
- Idempotencia por `ref`; un único lock por impresora (GUI y web); Flask se arranca una sola vez.
- Rutas junto al exe (`config.ruta`), log rotativo `fiscal_hka80.log` (tramas en DEBUG).
- `simulador.py` (impresora simulada a nivel serial; `python simulador.py 5055` levanta la API) y
  `tests/test_pasarela.py` (16 pruebas: `.venv\Scripts\python -m unittest discover -s tests`).

Módulo 15.0.1.1.0:
- Campos en la factura: `gs_fiscal_impresa`, `gs_fiscal_numero`, `gs_fiscal_numero_confirmado`,
  `gs_fiscal_serial`, `gs_fiscal_fecha`, `gs_fiscal_intento`. Botón oculto si ya está impresa o no es
  factura/NC de cliente; "Desmarcar impresión fiscal" (solo administrador de contabilidad, incrementa
  `gs_fiscal_intento` para que la pasarela acepte la nueva ref). El admin puede editar nº y serial a mano.
- `SELECT … FOR UPDATE NOWAIT` evita dos envíos simultáneos.
- Moneda: `res.company.gs_fiscal_currency_id` (la migración pone VEF/VES); otra moneda → error.
- Tasas: `account.tax.gs_fiscal_tasa` (E/G/R/A/P/"no va"); vacío → por porcentaje (0/16/8/31). Sin impuesto → exento.
- Renglones sin producto ahora se imprimen; negativos o cantidad ≤ 0 → error claro antes de enviar.
- NC: factura afectada = `gs_fiscal_numero` de la original, o su nombre interno si es anterior al cambio.
  El serial sigue saliendo de la compañía (`fiscal_printer_serial`).
- Migración: marca como impresas las facturas con el mensaje de éxito en el chatter (4.685 en la copia Inhogar2026).
- Lista de facturas: columna opcional Nº fiscal y filtro "Sin imprimir en máquina fiscal".

Decisiones de Leonardo (2026-12-01):
- **Renglones negativos (cupones "DESCUENTO CUPON 10")**: Odoo muestra el error y NO envía la factura a
  la pasarela (la validación ocurre antes del POST). No convertirlos en descuento fiscal.
- **Pagos/IGTF**: se mantiene el cierre fijo `101` (Efectivo 1) por ahora.
- **Céntimos**: se acepta la diferencia de 1–2 céntimos (precio unitario redondeado a 2 decimales ×
  cantidad vs. subtotal de Odoo). No cuadrar con S2 por ahora.

Pendiente de confirmar: serial de la compañía (`1907018689`) distinto del de la licencia (`Z7C7018689`);
es el que se imprime como serial de la factura afectada en las NC.

## 7. Problemas detectados (para priorizar)

> Estado al 2026-12-01: resueltos 1–6, 8 (con bloqueo de negativos) y 10 (validación de moneda); 7 parcial
> (tasas por impuesto); 9 pendiente. De los técnicos: resueltos lock GUI/web, Flask duplicado, ReportXData,
> S5, LRC, rutas relativas y `/status`. Siguen: autenticación HTTP, clave de licencia en el exe.

Críticos / de negocio:
1. **No se guarda el nº fiscal ni el serial** en la factura; la NC manda como factura afectada el nº interno
   de Odoo (pendiente #15). La pasarela debería leer S1 tras el cierre y devolverlo; Odoo debería guardarlo.
2. **Sin protección contra doble impresión** (no hay estado fiscal en la factura; el botón sigue visible).
3. **Timeout de Odoo vs. lentitud**: `read_response` usa `read_until(ETX)`, pero ACK/NAK no traen ETX, así que
   **cada comando espera el timeout completo (2 s)**. Factura de 20 ítems ≈ 50 s; Odoo corta a 60 s → si
   expira, la impresora sigue imprimiendo y el usuario reintenta → duplicado. Leer 1 byte y, si es STX, leer hasta ETX+LRC.
4. **Errores dejan el documento abierto**: si falla un ítem se retorna sin enviar `7`; las respuestas de
   `iR*`/`iS*` en factura no se verifican. Siguiente factura falla por "transacción fiscal en curso".
5. **Caracteres no ASCII** (ñ, tildes: "baño", "grifería") → `encode("ascii")` lanza error a mitad del
   documento (ver punto 4). Hay que normalizar/transliterar y recortar (RIF/nombre 40, descripción 127, sin saltos de línea).
6. **Redondeo por truncamiento**: `int(price*100)` y `int(qty*1000)` (p. ej. `int(2.3*1000)` = 2299). Usar `round()`/Decimal.
7. **Impuestos**: cualquier tasa > 0 va como General; no hay Reducida ni Percibido; no se mira si el precio incluye IVA.
8. **Líneas sin producto se omiten** (cargos/servicios manuales) → el total fiscal no cuadra con Odoo.
   Cantidades/precios negativos (descuentos como línea) producen tramas inválidas.
9. **Pago fijo `101`** (Efectivo 1): no refleja divisas/IGTF; si se activa Flag 50 = 01 el cierre debe ser `199`.
   gs_ve_igtf ya calcula IGTF en Odoo: hay que decidir quién lo calcula para el documento fiscal.
10. Sin conversión ni validación de moneda (ver §6); debería usar los montos fiscales en Bs. de gs_ve_base.

Técnicos de la pasarela:
- HTTP sin autenticación en `0.0.0.0:5000` (cualquiera en la LAN puede emitir documentos fiscales). Servidor de desarrollo de Flask.
- La GUI usa la impresora **sin el lock** del servidor web → colisión si alguien pulsa un botón mientras Odoo imprime.
- `stop_server()` no detiene Flask; reconectar intenta abrir otro servidor en el mismo puerto (falla en silencio).
- `get_report_x_data` usa `ReportXData` sin importarlo → `NameError` ("Ver datos Reporte X" no funciona).
- `get_s5_status` compara contra un placeholder `"LRC_BYTE_AQUI"` → nunca reconoce la respuesta. `S5PrinterData` lee `parts[6]` validando solo `len>=6`.
- No se valida el LRC de las respuestas. `ReportXData` asume separadores `\n` e índices sin verificar contra el manual.
- `/status` devuelve `status:"success"` y un texto; el asistente de Odoo busca `estado`/`ultima_z` → muestra "Estado: success | Última Z: -".
- Rutas relativas para `license.key` / `allowed_serials.json`. Licencia con clave maestra embebida.

Técnicos del módulo:
- Botón visible en cualquier asiento publicado (facturas de proveedor, asientos manuales); debería limitarse a `out_invoice/out_refund`.
- Asistentes con acceso a `base.group_user`; el Z (cuando exista) debe restringirse.
- Manifiesto: autor en orden invertido, LGPL-3 (convención de venta: OPL-1), sin dependencia de gs_ve_base.
- `menuitems.xml` con `noupdate="1"`. `account_move.zip` suelto. `.vscode/` dentro del módulo.

## 8. Antes de modificar

- Hacer commit del estado actual en ambos repos (lo que corre en producción hoy) antes de cambiar nada.
- Probar la pasarela sin impresora: no hay simulador. Conviene crear un `FiscalPrinter` simulado (responde ACK,
  S1 con un serial y contadores) para probar Odoo ↔ pasarela en esta PC; la impresora real solo está en la tienda.
- Cualquier cambio del contrato HTTP debe ser **compatible hacia atrás** o desplegarse a la vez en Odoo (servidor)
  y en el exe de cada caja.
- Despliegue de la pasarela: copiar `FiscalHKA80.exe` + `license.key` (generada con el serial de esa impresora)
  + `allowed_serials.json` a la PC de caja.
