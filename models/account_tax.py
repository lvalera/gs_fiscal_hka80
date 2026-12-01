# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

GS_FISCAL_TASAS = [
    ("E", "Exento"),
    ("G", "Tasa 1 - General"),
    ("R", "Tasa 2 - Reducida"),
    ("A", "Tasa 3 - Adicional"),
    ("P", "Tasa 4 - Percibido"),
    ("no", "No va a la impresora"),
]
# Porcentajes habituales en Venezuela cuando el impuesto no tiene la tasa indicada.
TASA_POR_PORCENTAJE = {0.0: "E", 16.0: "G", 8.0: "R", 31.0: "A"}


class AccountTax(models.Model):
    _inherit = "account.tax"

    gs_fiscal_tasa = fields.Selection(
        GS_FISCAL_TASAS,
        string="Tasa en impresora fiscal",
        help="Con qué tasa programada en la impresora fiscal se imprime este impuesto. "
        "Vacío: se deduce del porcentaje (0 % exento, 16 % general, 8 % reducida, 31 % adicional). "
        "«No va a la impresora»: el impuesto se ignora al imprimir (p. ej. retenciones).",
    )

    def _gs_fiscal_tasa_efectiva(self, etiqueta=""):
        self.ensure_one()
        if self.gs_fiscal_tasa:
            return self.gs_fiscal_tasa
        if self.amount_type == "percent":
            for porcentaje, tasa in TASA_POR_PORCENTAJE.items():
                if float_compare(self.amount, porcentaje, precision_digits=4) == 0:
                    return tasa
        raise UserError(_(
            "«%s»: el impuesto «%s» no tiene una tasa de impresora fiscal reconocible. "
            "Indíquela en el impuesto (campo «Tasa en impresora fiscal»)."
        ) % (etiqueta, self.name))
