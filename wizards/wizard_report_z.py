# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError


class FiscalPrinterZReportWizard(models.TransientModel):
    """Reporte X (lectura del día) o Z (cierre diario) en la impresora fiscal."""

    _name = "gs.fiscal.printer.z.report.wizard"
    _description = "Asistente Reporte X / Z de la impresora fiscal"

    tipo = fields.Selection(
        [("X", "Reporte X (lectura, no cierra el día)"), ("Z", "Reporte Z (cierre diario)")],
        string="Reporte",
        required=True,
        default="X",
    )
    confirm = fields.Boolean(
        string="Confirmo emitir el Reporte Z",
        help="El Reporte Z cierra la jornada fiscal y reinicia los acumuladores del día. No se puede deshacer.",
    )
    resultado = fields.Text(string="Resultado", readonly=True)

    def action_generate_z(self):
        self.ensure_one()
        if self.tipo == "Z":
            if not self.env.user.has_group("gs_fiscal_hka80.group_fiscal_reporte_z"):
                raise UserError(_("No tiene permiso para emitir el Reporte Z (cierre diario)."))
            if not self.confirm:
                raise UserError(_("Marque la confirmación para emitir el Reporte Z."))
        mensaje, datos = self.env["fiscal.printer.service"].print_report(self.tipo)
        texto = mensaje
        if datos.get("contador_z") and self.tipo == "Z" and "Nº" not in mensaje:
            texto += _(" Cierre Z Nº %s.") % datos["contador_z"]
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Reporte %s") % self.tipo,
                "message": texto,
                "type": "success",
                "sticky": self.tipo == "Z",
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
