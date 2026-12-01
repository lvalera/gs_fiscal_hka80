# -*- coding: utf-8 -*-
"""15.0.1.1.0: estado fiscal en la factura.

- Marca como impresas las facturas/NC que ya se enviaron con éxito (mensaje del chatter
  "... a la impresora fiscal exitosamente."), con la fecha del primer envío, para que el
  botón no vuelva a aparecer en ellas. No tienen nº fiscal: no se guardaba.
- Moneda de la impresora: bolívar (VES o VEF) si existe y está activo.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute(
        """
        UPDATE account_move am
           SET gs_fiscal_impresa = TRUE,
               gs_fiscal_fecha = m.fecha
          FROM (SELECT res_id, MIN(date) AS fecha
                  FROM mail_message
                 WHERE model = 'account.move'
                   AND body ILIKE '%%a la impresora fiscal exitosamente%%'
                 GROUP BY res_id) m
         WHERE am.id = m.res_id
           AND am.move_type IN ('out_invoice', 'out_refund')
           AND NOT COALESCE(am.gs_fiscal_impresa, FALSE)
        """
    )
    _logger.info("gs_fiscal_hka80: %s documentos marcados como impresos en máquina fiscal", cr.rowcount)

    cr.execute(
        """
        SELECT c.id, c.name
          FROM res_currency c
          LEFT JOIN account_move am
                 ON am.currency_id = c.id AND am.move_type = 'out_invoice'
         WHERE c.name IN ('VES', 'VEF') AND c.active
         GROUP BY c.id, c.name
         ORDER BY COUNT(am.id) DESC, c.name = 'VES' DESC
         LIMIT 1
        """
    )
    fila = cr.fetchone()
    if fila:
        cr.execute(
            "UPDATE res_company SET gs_fiscal_currency_id = %s WHERE gs_fiscal_currency_id IS NULL",
            (fila[0],),
        )
        _logger.info("gs_fiscal_hka80: moneda de la impresora fiscal = %s", fila[1])
