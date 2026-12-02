# -*- coding: utf-8 -*-
from odoo import models, fields


class FiscalPrinterStatusWizard(models.TransientModel):
    _name = "gs.fiscal.printer.status.wizard"
    _description = "Wizard Consultar Estatus Impresora Fiscal"

    notes = fields.Text(
        string="Información",
        default="Este wizard consultará el estatus de la impresora fiscal.",
        readonly=True,
    )
    status_summary = fields.Char(string="Resumen", readonly=True)
    http_code = fields.Char(string="HTTP", readonly=True)
    raw_json = fields.Text(string="Respuesta (JSON/Texto)", readonly=True)
    error_msg = fields.Text(string="Error", readonly=True)

    def action_check_status(self):
        self.ensure_one()
        service = self.env["fiscal.printer.service"]
        resp = service.get_printer_status()

        raw_text = resp.get("raw_text")
        data = resp.get("data")
        raw_display = (
            raw_text
            if raw_text
            else (data if isinstance(data, (str, dict, list)) else "")
        )

        vals = {
            "status_summary": resp.get("status_summary"),
            "http_code": str(resp.get("http_code")) if resp.get("http_code") else "",
            "raw_json": (
                raw_display if isinstance(raw_display, str) else str(raw_display)
            ),
            "error_msg": resp.get("error") or "",
        }
        self.write(vals)

        # Intento de notificación si la API existe (versiones más nuevas)
        user = self.env.user
        message = (
            resp.get("status_summary")
            if resp.get("ok")
            else (resp.get("error") or "Error desconocido")
        )
        if resp.get("ok") and hasattr(user, "notify_success"):
            user.notify_success(message=message)
        elif (not resp.get("ok")) and hasattr(user, "notify_warning"):
            user.notify_warning(message=message)
        # Si no existen esos métodos en esta versión, simplemente mostramos todo en el formulario.

        # Reabrimos el wizard con los datos ya escritos
        return {
            "type": "ir.actions.act_window",
            "name": "Estado de la impresora fiscal",
            "res_model": self._name,
            "view_mode": "form",
            "res_id": self.id,
            "target": "new",
            "context": self.env.context,
        }
