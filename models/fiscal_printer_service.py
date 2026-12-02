# -*- coding: utf-8 -*-
import logging
import requests
from urllib.parse import urlparse
from odoo import models, api
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class FiscalPrinterService(models.AbstractModel):
    _name = "fiscal.printer.service"
    _description = "Servicio Helper Impresora Fiscal HKA80"

    ENDPOINTS = {
        "status": "/status",
        "invoice": "/invoice",
        "credit_note": "/credit_note",
        "report": "/report",
        "reprint": "/reprint",
    }

    DEFAULT_TIMEOUT = 10
    # Reportes Z y reimpresiones pueden tardar: la pasarela espera hasta 180 s a que terminen.
    REPORT_TIMEOUT = 240

    @api.model
    def _normalize_base(self, raw_url: str) -> str:
        """
        Normaliza la URL base eliminando cualquier path (ej. /imprimir, /invoice, /api, etc.)
        y devolviendo siempre: esquema://host[:puerto]/
        """
        raw_url = (raw_url or "").strip()
        if not raw_url:
            raise UserError("Configure la URL del spooler en Ajustes de la Compañía.")
        if not raw_url.startswith(("http://", "https://")):
            # Asumimos http si el usuario solo puso IP:puerto
            raw_url = "http://" + raw_url
        parsed = urlparse(raw_url)
        if not parsed.scheme or not parsed.netloc:
            raise UserError("La URL del spooler no es válida.")
        base = f"{parsed.scheme}://{parsed.netloc}/"
        return base

    @api.model
    def _get_spooler_url(self, company=None):
        company = company or self.env.company
        return self._normalize_base(company.fiscal_printer_spooler_url)

    @api.model
    def _build_endpoint_url(self, key, company=None):
        base = self._get_spooler_url(company=company)
        endpoint_path = self.ENDPOINTS.get(key)
        if not endpoint_path:
            raise UserError(f"Endpoint desconocido: {key}")
        if endpoint_path.startswith("/"):
            endpoint_path = endpoint_path[1:]
        return base + endpoint_path

    @api.model
    def _http_request(self, method, url, payload=None, timeout=None):
        timeout = timeout or self.DEFAULT_TIMEOUT
        try:
            _logger.debug(
                "[FiscalPrinterService] %s %s payload=%s", method, url, payload
            )
            if method == "GET":
                resp = requests.get(url, timeout=timeout)
            else:
                resp = requests.request(method, url, json=payload, timeout=timeout)

            content_type = resp.headers.get("Content-Type", "")
            parsed = None
            if "json" in content_type.lower():
                try:
                    parsed = resp.json()
                except ValueError:
                    parsed = None

            ok = 200 <= resp.status_code < 300
            result = {
                "ok": ok,
                "http_code": resp.status_code,
                "data": parsed,
                "error": None if ok else f"HTTP {resp.status_code}",
                "raw_text": resp.text,
            }
            if not ok:
                _logger.warning(
                    "[FiscalPrinterService] Error HTTP url=%s code=%s body=%s",
                    url,
                    resp.status_code,
                    resp.text,
                )
            return result

        except requests.exceptions.RequestException as e:
            _logger.error(
                "[FiscalPrinterService] Excepción de red url=%s error=%s", url, e
            )
            return {
                "ok": False,
                "http_code": None,
                "data": None,
                "error": str(e),
                "raw_text": None,
            }

    @api.model
    def get_printer_status(self, company=None):
        url = self._build_endpoint_url("status", company=company)
        response = self._http_request("GET", url)

        if response["ok"]:
            data = response.get("data") or {}
            if isinstance(data, dict):
                estado = data.get("estado") or data.get("status") or "Desconocido"
                if data.get("error") and data.get("error") != "Ningún error":
                    estado = "%s / %s" % (estado, data["error"])
                ultima_z = data.get("ultima_z") or data.get("last_z") or "-"
                summary = f"Estado: {estado} | Impresora: {data.get('serial') or '-'} | Última Z: {ultima_z}"
            else:
                summary = "Respuesta no JSON legible."
        else:
            data = response.get("data") if isinstance(response.get("data"), dict) else {}
            if data.get("message"):
                # La pasarela respondió (p. ej. 503: abierta pero sin impresora): mostrar su explicación.
                summary = f"Error: {data['message']}"
            elif response.get("http_code") is None:
                summary = (
                    "Error: no se pudo conectar con la pasarela. Verifique que esté abierta en la caja "
                    "y que la URL configurada sea la que muestra la pasarela."
                )
            else:
                summary = f"Error: {response.get('error') or 'Desconocido'}"

        response["status_summary"] = summary
        return response

    @api.model
    def _post_operacion(self, key, payload, company=None):
        """POST a la pasarela; devuelve (mensaje, data) o lanza UserError con el motivo."""
        url = self._build_endpoint_url(key, company=company)
        resp = self._http_request("POST", url, payload=payload, timeout=self.REPORT_TIMEOUT)
        data = resp.get("data") if isinstance(resp.get("data"), dict) else {}
        mensaje = data.get("message") or resp.get("raw_text") or resp.get("error") or ""
        if not resp["ok"] or data.get("status") != "success":
            if resp.get("http_code") is None:
                raise UserError(
                    "No se pudo conectar con el servicio de la impresora fiscal. Verifique que el "
                    "programa esté abierto y con la impresora conectada.\n\n%s" % (resp.get("error") or "")
                )
            if resp.get("http_code") == 404:
                raise UserError(
                    "La pasarela de la impresora fiscal es una versión anterior y no tiene esta "
                    "función. Actualice FiscalHKA80.exe en la caja."
                )
            raise UserError("La impresora fiscal no completó la operación.\n\n%s" % mensaje)
        return mensaje, data.get("data") or {}

    @api.model
    def print_report(self, tipo, company=None):
        """Imprime el Reporte X o Z. Z = cierre diario (requiere confirmación en la pasarela)."""
        tipo = (tipo or "").upper()
        payload = {"tipo": tipo}
        if tipo == "Z":
            payload["confirmar"] = True
        return self._post_operacion("report", payload, company=company)

    @api.model
    def reprint(self, tipo, desde, hasta=None, serial=None, company=None):
        """Copia de documentos desde la memoria de auditoría (tipo: factura | nota_credito).

        serial: impresora que emitió el documento; la pasarela rechaza la copia si la conectada es otra
        (cada impresora tiene su propia numeración).
        """
        payload = {"tipo": tipo, "desde": desde}
        if hasta:
            payload["hasta"] = hasta
        if serial:
            payload["serial"] = serial
        return self._post_operacion("reprint", payload, company=company)
