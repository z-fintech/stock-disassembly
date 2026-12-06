from odoo import api, fields, models


class StockLocation(models.Model):
    _inherit = 'stock.location'

    is_disassembly_location = fields.Boolean(
        string='Disassembly Clearing Location', copy=False, readonly=True,
        help="Technical clearing location used by the Disassembly documents.")

    @api.model
    def _get_disassembly_location(self, company):
        """Clearing location (usage 'production', so it is NOT a valued location) used
        as the counterpart of every disassembly move. One per company."""
        company = company.sudo()
        location = self.sudo().with_context(active_test=False).search([
            ('usage', '=', 'production'),
            ('company_id', '=', company.id),
            ('is_disassembly_location', '=', True),
        ], limit=1)
        if location:
            return location
        parent = self.env.ref('stock.stock_location_locations_virtual', raise_if_not_found=False)
        vals = {
            'name': self.env._('Disassembly'),
            'usage': 'production',
            'company_id': company.id,
            'location_id': parent.id if parent else False,
            'is_disassembly_location': True,
        }
        account = False
        if 'stock_account_production_cost_id' in company._fields:
            account = company.stock_account_production_cost_id
        account = account or company.account_stock_valuation_id
        vals['valuation_account_id'] = account.id
        return self.sudo().create(vals)
