# -*- coding: utf-8 -*-
import json
import requests
from odoo import models, fields, api
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = "account.move"

    def action_send_to_fiscal_printer(self):
        """
        Prepara los datos de la factura o nota de crédito en formato JSON y los envía
        al endpoint del spooler de la impresora fiscal.
        """
        self.ensure_one()  # Nos aseguramos de que solo se procese una factura a la vez

        # --- DETERMINAR TIPO DE DOCUMENTO ---
        if self.move_type == "out_invoice":
            endpoint_key = "invoice"
            payload_extra = {}
        elif self.move_type == "out_refund":
            endpoint_key = "credit_note"

            # Validaciones para Nota de Crédito
            if not self.reversed_entry_id:
                # Intentar buscar por referencia si no está linkeado directamente (caso raro en Odoo estándar pero posible)
                raise UserError(
                    "Esta Nota de Crédito no está asociada a una factura original (campo 'reversed_entry_id' vacío). Asegúrese de crear la rectificativa desde la factura original."
                )

            serial = self.company_id.fiscal_printer_serial
            if not serial:
                raise UserError(
                    "Configure el Serial de la Impresora Fiscal en los ajustes de la compañía para emitir Notas de Crédito."
                )

            # Formatear fecha DD-MM-AAAA
            inv_date = self.reversed_entry_id.invoice_date
            date_str = inv_date.strftime("%d-%m-%Y") if inv_date else ""

            # El número de factura afectada debe ser el número fiscal si existe, o el nombre interno
            # Asumimos que el nombre interno (ej. INV/2023/0001) es lo que se tiene.
            # En una implementación real, se debería guardar el número fiscal retornado por la impresora en la factura original.
            affected_number = self.reversed_entry_id.name

            payload_extra = {
                "affected_doc": {
                    "number": affected_number,
                    "date": date_str,
                    "serial": serial,
                }
            }
        else:
            raise UserError("Tipo de documento no soportado para impresión fiscal.")

        # --- CONFIGURACIÓN ---
        # Obtenemos la URL del spooler usando el servicio helper
        spooler_url = self.env["fiscal.printer.service"]._build_endpoint_url(
            endpoint_key
        )

        # Preparamos los datos del cliente
        payload = {
            "customer_data": {
                "name": self.partner_id.name,
                "rif": self.partner_id.vat or "N/A",
            },
            "items": [],
        }
        payload.update(payload_extra)

        # Recorremos las líneas de la factura para agregarlas a los items
        for line in self.invoice_line_ids:
            # Ignoramos líneas que no sean productos (ej. secciones o notas)
            if not line.product_id:
                continue

            # Asumimos que el impuesto es el primero de la lista
            tax_amount = line.tax_ids[0].amount if line.tax_ids else 0.0

            # Mapeamos la tasa de impuesto al formato requerido
            if tax_amount > 0:
                tax_rate_str = "Tasa General (G)"
            else:
                tax_rate_str = "Exento (E)"

            item_data = {
                "desc": line.name,
                "qty": line.quantity,
                "price": line.price_subtotal / line.quantity if line.quantity else 0.0,
                "tax_rate": tax_rate_str,
            }
            payload["items"].append(item_data)

        # Enviamos la petición al spooler
        try:
            headers = {"Content-Type": "application/json"}
            # Aumentamos el timeout a 60 segundos porque la impresión física es lenta
            response = requests.post(
                spooler_url, data=json.dumps(payload), headers=headers, timeout=60
            )

            # Verificamos la respuesta del servidor
            if response.status_code == 200:
                # Si todo sale bien, Odoo mostrará una notificación al usuario
                # y opcionalmente podemos registrarlo en el chatter de la factura
                doc_type_msg = (
                    "Nota de Crédito" if self.move_type == "out_refund" else "Factura"
                )
                self.message_post(
                    body=f"{doc_type_msg} enviada a la impresora fiscal exitosamente."
                )
                return {
                    "type": "ir.actions.client",
                    "tag": "display_notification",
                    "params": {
                        "title": "Éxito",
                        "message": f"La {doc_type_msg} ha sido enviada a la impresora fiscal.",
                        "type": "success",
                        "sticky": False,
                    },
                }
            else:
                # Si el spooler devuelve un error
                raise UserError(
                    f"Error al contactar la impresora fiscal. El servidor respondió: {response.status_code} - {response.text}"
                )

        except requests.exceptions.RequestException as e:
            # Si no se puede conectar con el spooler
            raise UserError(
                f"No se pudo conectar con el servicio de la impresora fiscal. Verifique que el programa esté encendido y la URL sea correcta.\n\nError: {e}"
            )
