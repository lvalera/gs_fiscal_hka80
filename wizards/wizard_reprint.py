# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class FiscalPrinterReprintWizard(models.TransientModel):
    """Copia de facturas / notas de crédito desde la memoria de auditoría de la impresora.

    La copia NO es un documento fiscal nuevo: no cambia contadores ni el estado de la factura.
    """

    _name = "gs.fiscal.printer.reprint.wizard"
    _description = "Asistente para reimprimir documentos fiscales"

    tipo = fields.Selection(
        [("factura", "Factura"), ("nota_credito", "Nota de crédito")],
        string="Documento",
        required=True,
        default="factura",
    )
    desde = fields.Integer(string="Desde Nº fiscal", required=True)
    hasta = fields.Integer(string="Hasta Nº fiscal", help="Para un rango. En 0: solo el documento «Desde».")
    move_id = fields.Many2one("account.move", string="Documento de Odoo", readonly=True)
    serial = fields.Char(
        string="Impresora (serial)",
        help="Impresora que emitió el documento. Si se indica y la conectada a la pasarela es otra, la "
        "copia se rechaza: cada impresora tiene su propia numeración. Vacío: no se verifica.",
    )

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        move = self.env["account.move"].browse(self.env.context.get("active_id"))
        if self.env.context.get("active_model") == "account.move" and move.exists():
            vals["move_id"] = move.id
            vals["tipo"] = "nota_credito" if move.move_type == "out_refund" else "factura"
            if move.gs_fiscal_numero and move.gs_fiscal_numero.strip().isdigit():
                vals["desde"] = int(move.gs_fiscal_numero)
            vals["serial"] = move.gs_fiscal_serial or False
        return vals

    def action_reprint(self):
        self.ensure_one()
        if self.desde <= 0:
            raise UserError(_("Indique el número fiscal a reimprimir."))
        hasta = self.hasta or self.desde
        if hasta < self.desde:
            raise UserError(_("«Hasta» no puede ser menor que «Desde»."))
        mensaje, _datos = self.env["fiscal.printer.service"].reprint(
            self.tipo, self.desde, hasta, serial=(self.serial or "").strip() or None
        )
        if self.move_id:
            self.move_id._gs_fiscal_nota(_("Copia reimpresa en la impresora fiscal por %s. %s")
                                      % (self.env.user.name, mensaje))
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Reimpresión fiscal"),
                "message": mensaje,
                "type": "success",
                "sticky": False,
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
