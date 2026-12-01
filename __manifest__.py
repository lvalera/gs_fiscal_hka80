# -*- coding: utf-8 -*-
{
    "name": "Conector Impresora Fiscal HKA80",
    "version": "15.0.1.0.0",
    "summary": "Envía facturas desde Odoo al spooler de la impresora fiscal HKA80.",
    "author": "Grupo Systematrix / Leonardo Valera",
    "category": "Accounting/Localizations",
    "depends": [
        "account",
        "web",
    ],
    "data": [
        "security/ir.model.access.csv",
        "views/menuitems.xml",
        "views/account_move_view.xml",
        "views/res_company_view.xml",
        "views/wizard_printer_status_view.xml",
        "views/wizard_report_z_view.xml",
    ],
    "installable": True,
    "application": True,
    "auto_install": False,
    "license": "LGPL-3",
}
