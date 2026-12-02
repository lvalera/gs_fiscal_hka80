# -*- coding: utf-8 -*-
import logging

import psycopg2
import requests

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

_logger = logging.getLogger(__name__)

# Segundos que Odoo espera a la pasarela. Debe cubrir la impresión completa: la pasarela
# espera hasta 90 s a que la impresora termine antes de leer el número fiscal.
FISCAL_TIMEOUT = 180

# Texto que entiende la pasarela por cada tasa (ver account_tax.GS_FISCAL_TASAS).
TASA_PASARELA = {
    "E": "Exento (E)",
    "G": "Tasa General (G)",
    "R": "Tasa Reducida (R)",
    "A": "Tasa Adicional (A)",
    "P": "Percibido (P)",
}
TIPOS_FISCALES = ("out_invoice", "out_refund")


class AccountMove(models.Model):
    _inherit = "account.move"

    gs_fiscal_impresa = fields.Boolean(
        string="Impresa en máquina fiscal", copy=False, readonly=True, tracking=True,
        help="Marcada al imprimir el documento en la impresora fiscal. Impide imprimirlo dos veces.",
    )
    gs_fiscal_numero = fields.Char(
        string="Nº fiscal", copy=False, readonly=True, tracking=True,
        help="Número asignado por la impresora fiscal (leído con el status S1 al cerrar el documento).",
    )
    gs_fiscal_numero_confirmado = fields.Boolean(
        string="Nº fiscal confirmado", copy=False, readonly=True,
        help="La impresora aumentó su contador exactamente en uno al emitir este documento.",
    )
    gs_fiscal_serial = fields.Char(string="Serial máquina fiscal", copy=False, readonly=True)
    gs_fiscal_fecha = fields.Datetime(string="Fecha de impresión fiscal", copy=False, readonly=True)
    gs_fiscal_intento = fields.Integer(
        string="Reimpresiones autorizadas", copy=False, readonly=True,
        help="Veces que un administrador desmarcó el documento para volver a imprimirlo.",
    )

    # ------------------------------------------------------------------ acciones
    def action_send_to_fiscal_printer(self):
        """Envía la factura o nota de crédito a la pasarela de la impresora fiscal."""
        self.ensure_one()
        self._gs_fiscal_validar_envio()
        self._gs_fiscal_bloquear()

        tipo = "credit_note" if self.move_type == "out_refund" else "invoice"
        url = self.env["fiscal.printer.service"]._build_endpoint_url(tipo, company=self.company_id)
        payload = self._gs_fiscal_payload()
        _logger.info("Enviando %s a la impresora fiscal (%s)", self.name, url)

        try:
            response = requests.post(url, json=payload, timeout=FISCAL_TIMEOUT)
        except requests.exceptions.Timeout:
            raise UserError(_(
                "La impresora fiscal no terminó de responder a tiempo.\n\n"
                "Es posible que el documento sí se haya impreso: revise el papel. "
                "Puede volver a presionar el botón sin riesgo: la pasarela reconoce "
                "el documento y no lo imprime dos veces."
            ))
        except requests.exceptions.RequestException as e:
            raise UserError(_(
                "No se pudo conectar con el servicio de la impresora fiscal. Verifique que "
                "el programa esté abierto, con la impresora conectada, y que la URL sea correcta.\n\n"
                "Error: %s"
            ) % e)

        try:
            respuesta = response.json()
        except ValueError:
            respuesta = {}
        mensaje = respuesta.get("message") or response.text

        if response.status_code != 200 or respuesta.get("status", "success") != "success":
            raise UserError(_("La impresora fiscal no emitió el documento.\n\n%s") % mensaje)

        datos = respuesta.get("data") or {}
        self._gs_fiscal_registrar(datos, mensaje, duplicado=respuesta.get("duplicado"))
        doc = self._gs_fiscal_nombre_doc()
        texto = (
            _("%s impresa en la máquina fiscal. Nº fiscal %s.") % (doc, self.gs_fiscal_numero)
            if self.gs_fiscal_numero
            else _("%s impresa en la máquina fiscal (sin número fiscal leído).") % doc
        )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Impresora fiscal"),
                "message": texto,
                "type": "success" if self.gs_fiscal_numero_confirmado else "warning",
                "sticky": not self.gs_fiscal_numero_confirmado,
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    def action_gs_fiscal_desmarcar(self):
        """Administradores: permite volver a imprimir (p. ej. si el papel se dañó y se anuló)."""
        if not self.env.user.has_group("account.group_account_manager"):
            raise UserError(_("Solo un administrador de contabilidad puede desmarcar la impresión fiscal."))
        for move in self.filtered("gs_fiscal_impresa"):
            numero = move.gs_fiscal_numero or _("sin número")
            move.write({
                "gs_fiscal_impresa": False,
                "gs_fiscal_numero": False,
                "gs_fiscal_numero_confirmado": False,
                "gs_fiscal_serial": False,
                "gs_fiscal_fecha": False,
                "gs_fiscal_intento": move.gs_fiscal_intento + 1,
            })
            move._gs_fiscal_nota(_(
                "Impresión fiscal desmarcada por %s (antes: Nº fiscal %s). Se podrá volver a imprimir."
            ) % (self.env.user.name, numero))
        return True

    # ------------------------------------------------------------------ ayudas
    def _gs_fiscal_nombre_doc(self):
        return _("Nota de Crédito") if self.move_type == "out_refund" else _("Factura")

    def _gs_fiscal_ref(self):
        """Identificador para la pasarela: una misma ref nunca se imprime dos veces."""
        ref = "%s:account.move:%s" % (self.env.cr.dbname, self.id)
        return "%s:%s" % (ref, self.gs_fiscal_intento) if self.gs_fiscal_intento else ref

    def _gs_fiscal_validar_envio(self):
        if self.move_type not in TIPOS_FISCALES:
            raise UserError(_("Solo las facturas y notas de crédito de cliente se imprimen en la máquina fiscal."))
        if self.state != "posted":
            raise UserError(_("El documento debe estar publicado para imprimirlo en la máquina fiscal."))
        if self.gs_fiscal_impresa:
            raise UserError(_(
                "Este documento ya se imprimió en la máquina fiscal (Nº fiscal %s). "
                "No se puede imprimir dos veces."
            ) % (self.gs_fiscal_numero or _("sin número")))
        moneda = self.company_id.gs_fiscal_currency_id
        if moneda and self.currency_id != moneda:
            raise UserError(_(
                "La impresora fiscal trabaja en %s y este documento está en %s. "
                "Emita el documento en %s para imprimirlo."
            ) % (moneda.name, self.currency_id.name, moneda.name))

    def _gs_fiscal_bloquear(self):
        """Evita dos envíos simultáneos del mismo documento (doble clic, dos usuarios)."""
        try:
            with self.env.cr.savepoint(flush=False):
                self.env.cr.execute(
                    "SELECT id FROM account_move WHERE id = %s FOR UPDATE NOWAIT", (self.id,)
                )
        except psycopg2.errors.LockNotAvailable:
            raise UserError(_(
                "Este documento se está enviando a la impresora fiscal en este momento. "
                "Espere a que termine."
            ))

    def _gs_fiscal_items(self):
        items, errores = [], []
        for line in self.invoice_line_ids.filtered(lambda l: not l.display_type):
            etiqueta = line.name or (line.product_id.display_name or "")
            if float_compare(line.quantity, 0.0, precision_digits=3) <= 0:
                errores.append(_("«%s»: la cantidad debe ser mayor que cero.") % etiqueta)
                continue
            if line.currency_id.compare_amounts(line.price_subtotal, 0.0) < 0:
                errores.append(_(
                    "«%s»: tiene monto negativo. La impresora no admite renglones negativos; "
                    "aplique el descuento en el renglón del producto."
                ) % etiqueta)
                continue
            try:
                tasa = line._gs_fiscal_tasa()
            except UserError as e:
                errores.append(str(e.args[0]))
                continue
            items.append({
                "desc": etiqueta,
                "qty": line.quantity,
                "price": line.price_subtotal / line.quantity,  # sin IVA, con el descuento del renglón
                "tax_rate": TASA_PASARELA[tasa],
            })
        if errores:
            raise UserError(_("No se puede imprimir en la máquina fiscal:\n\n- %s") % "\n- ".join(errores))
        if not items:
            raise UserError(_("El documento no tiene renglones para imprimir."))
        return items

    def _gs_fiscal_payload(self):
        payload = {
            "ref": self._gs_fiscal_ref(),
            "customer_data": {
                "name": self.partner_id.name,
                "rif": self.partner_id.vat or self.partner_id.commercial_partner_id.vat or "N/A",
            },
            "items": self._gs_fiscal_items(),
        }
        if self.move_type == "out_refund":
            original = self.reversed_entry_id
            if not original:
                raise UserError(_(
                    "Esta Nota de Crédito no está asociada a una factura original. "
                    "Créela con el botón «Nota de crédito» desde la factura."
                ))
            # Serial de la máquina que emitió la factura original (cada factura guarda el suyo).
            # Facturas impresas antes de guardarlo: el serial de la compañía si está configurado;
            # si no, va vacío y la pasarela usa el de la impresora conectada.
            serial = original.gs_fiscal_serial or self.company_id.fiscal_printer_serial or ""
            fecha = original.invoice_date
            payload["affected_doc"] = {
                # Facturas impresas antes de guardar el nº fiscal: se usa el nº interno (como antes).
                "number": original.gs_fiscal_numero or original.name,
                "date": fecha.strftime("%d-%m-%Y") if fecha else "",
                "serial": serial,
            }
        return payload

    def _gs_fiscal_registrar(self, datos, mensaje, duplicado=False):
        numero = (datos.get("numero_fiscal") or "").strip() or False
        self.write({
            "gs_fiscal_impresa": True,
            "gs_fiscal_numero": numero,
            "gs_fiscal_numero_confirmado": bool(numero and datos.get("numero_confirmado")),
            "gs_fiscal_serial": (datos.get("serial") or "").strip() or False,
            "gs_fiscal_fecha": fields.Datetime.now(),
        })
        partes = [_("%s enviada a la impresora fiscal exitosamente.") % self._gs_fiscal_nombre_doc()]
        if numero:
            partes.append(_("Nº fiscal: %s") % numero)
            if not datos.get("numero_confirmado"):
                partes.append(_("(no confirmado: verifique contra el papel)"))
        if duplicado:
            partes.append(_("La pasarela ya lo había impreso; no se reimprimió."))
        if mensaje:
            partes.append("<br/><small>%s</small>" % mensaje)
        self._gs_fiscal_nota(" ".join(partes))

    def _gs_fiscal_nota(self, cuerpo):
        """Deja constancia en el historial sin poner en riesgo el registro fiscal.

        message_post falla, p. ej., si el usuario no tiene correo electrónico: ese error deshacía
        también la marca de impresa y el Nº fiscal de un documento que YA salió en papel. Se intenta
        con el usuario; si falla, como OdooBot; si también falla, solo queda en el log del servidor.
        """
        for registro in (self, self.sudo().with_user(self.env.ref("base.user_root"))):
            try:
                with self.env.cr.savepoint():
                    registro.message_post(body=cuerpo)
                return True
            except Exception:
                _logger.warning("No se pudo registrar en el historial de %s: %s", self.display_name, cuerpo,
                                exc_info=True)
        return False


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _gs_fiscal_tasa(self):
        """Código de tasa fiscal (E/G/R/A/P) del renglón según su impuesto."""
        self.ensure_one()
        impuestos = self.tax_ids.filtered(lambda t: t.gs_fiscal_tasa != "no")
        if not impuestos:
            return "E"
        if len(impuestos) > 1:
            raise UserError(_(
                "«%s»: tiene varios impuestos (%s). Marque en el impuesto cuál no va a la impresora "
                "(campo «Tasa en impresora fiscal»)."
            ) % (self.name, ", ".join(impuestos.mapped("name"))))
        return impuestos._gs_fiscal_tasa_efectiva(etiqueta=self.name)
