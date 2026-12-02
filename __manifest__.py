# -*- coding: utf-8 -*-
{
    "name": "Conector Impresora Fiscal HKA80",
    "version": "15.0.1.3.1",
    "summary": "Facturas y notas de crédito en la impresora fiscal HKA80: nº fiscal, Reportes X/Z y reimpresión.",
    "author": "Leonardo Valera / Grupo Systematrix",
    "category": "Accounting/Localizations",
    "depends": [
        "account",
        "web",
    ],
    "data": [
        "security/fiscal_security.xml",
        "security/ir.model.access.csv",
        "views/menuitems.xml",
        "views/wizard_printer_status_view.xml",
        "views/wizard_report_z_view.xml",
        "views/wizard_reprint_view.xml",
        "views/account_move_view.xml",
        "views/res_company_view.xml",
    ],
    "installable": True,
    "application": True,
    "auto_install": False,
    "license": "LGPL-3",
}
