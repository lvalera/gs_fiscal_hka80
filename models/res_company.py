# -*- coding: utf-8 -*-
from odoo import models, fields


class ResCompany(models.Model):
    _inherit = "res.company"

    fiscal_printer_spooler_url = fields.Char(
        string="URL del Spooler de Impresora Fiscal",
        help="La dirección IP y puerto del servicio que se conecta a la impresora fiscal. Ejemplo: http://192.168.1.100:5000",
    )

    fiscal_printer_serial = fields.Char(
        string="Serial de la Impresora Fiscal",
        help="El serial de la impresora fiscal (ej. Z1A1234567). Requerido para Notas de Crédito.",
    )

    gs_fiscal_currency_id = fields.Many2one(
        "res.currency",
        string="Moneda de la impresora fiscal",
        help="Solo se imprimen documentos en esta moneda (en Venezuela, el bolívar). "
        "La impresora no convierte: imprime los montos tal como vienen. Vacío: no se valida.",
    )
