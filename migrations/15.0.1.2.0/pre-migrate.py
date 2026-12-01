# -*- coding: utf-8 -*-
"""15.0.1.2.0: los menús se cargaban con noupdate=1 y no se actualizaban (icono, grupos, nuevos
submenús). Se quita esa marca para que se apliquen los cambios de menuitems.xml."""


def migrate(cr, version):
    if not version:
        return
    cr.execute(
        """
        UPDATE ir_model_data
           SET noupdate = FALSE
         WHERE module = 'gs_fiscal_hka80'
           AND model = 'ir.ui.menu'
           AND noupdate
        """
    )
