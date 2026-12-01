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
    }

    DEFAULT_TIMEOUT = 10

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
                ultima_z = data.get("ultima_z") or data.get("last_z") or "-"
                summary = f"Estado: {estado} | Última Z: {ultima_z}"
            else:
                summary = "Respuesta no JSON legible."
        else:
            summary = f"Error: {response.get('error') or 'Desconocido'}"

        response["status_summary"] = summary
        return response
