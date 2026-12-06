from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class StockDisassemblyLine(models.Model):
    _name = 'stock.disassembly.line'
    _description = 'Stock Disassembly Line'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    disassembly_id = fields.Many2one('stock.disassembly', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='disassembly_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='disassembly_id.currency_id')
    state = fields.Selection(related='disassembly_id.state')
    bom_line_id = fields.Many2one('mrp.bom.line', string='BoM Line', ondelete='set null')
    product_id = fields.Many2one(
        'product.product', string='Component', required=True, check_company=True,
        domain="[('is_storable', '=', True)]")
    tracking = fields.Selection(related='product_id.tracking')
    uom_id = fields.Many2one(related='product_id.uom_id', string='Unit')
    expected_quantity = fields.Float('BoM Quantity', digits='Product Unit', compute='_compute_expected_quantity',
                                     store=True, help="Quantity computed from the Bill of Materials.")
    quantity = fields.Float('Quantity', digits='Product Unit', required=True, default=1.0)
    lot_id = fields.Many2one('stock.lot', string='Lot/Serial', check_company=True,
                             domain="[('product_id', '=', product_id)]")
    reference_cost = fields.Float('Ref. Unit Cost', digits='Product Price',
                                  help="Unit cost taken from the BoM line (or the component's cost).")
    cost = fields.Monetary('Allocated Cost', currency_field='currency_id', required=True, default=0.0,
                           help="Total value assigned to this component. You can edit it, but the sum "
                                "of all lines must equal the value of the disassembled product.")
    unit_cost = fields.Float('Unit Cost', digits='Product Price', compute='_compute_unit_cost')
    cost_share = fields.Float('Cost %', compute='_compute_cost_share', digits=(16, 2))
    move_id = fields.Many2one('stock.move', string='Stock Move', readonly=True, copy=False)
    move_value = fields.Monetary('Booked Value', currency_field='currency_id',
                                 related='move_id.value')

    @api.depends('bom_line_id', 'bom_line_id.product_qty', 'bom_line_id.uom_id', 'product_id',
                 'disassembly_id.product_qty', 'disassembly_id.bom_id', 'disassembly_id.product_id')
    def _compute_expected_quantity(self):
        for line in self:
            doc, bom_line = line.disassembly_id, line.bom_line_id
            if not bom_line or not doc.bom_id or not line.product_id:
                line.expected_quantity = 0.0
                continue
            line.expected_quantity = doc._bom_line_quantity(bom_line)

    @api.depends('cost', 'quantity')
    def _compute_unit_cost(self):
        for line in self:
            line.unit_cost = line.cost / line.quantity if line.quantity else 0.0

    @api.depends('cost', 'disassembly_id.line_ids.cost')
    def _compute_cost_share(self):
        for line in self:
            total = sum(line.disassembly_id.line_ids.mapped('cost'))
            line.cost_share = (line.cost / total * 100.0) if total else 0.0

    @api.onchange('product_id')
    def _onchange_product_id(self):
        for line in self:
            if line.product_id and not line.bom_line_id:
                line.reference_cost = line.product_id.with_company(line.company_id).standard_price

    @api.constrains('quantity', 'cost')
    def _check_values(self):
        for line in self:
            if line.uom_id.compare(line.quantity, 0) <= 0:
                raise ValidationError(self.env._("Quantity of %s must be positive.", line.product_id.display_name))
            if line.currency_id.compare_amounts(line.cost, 0) < 0:
                raise ValidationError(self.env._("The cost of %s cannot be negative.", line.product_id.display_name))

    def _check_parent_is_draft(self):
        if any(line.disassembly_id.state != 'draft' for line in self):
            raise UserError(self.env._("You can only modify the lines of a draft disassembly."))

    @api.model_create_multi
    def create(self, vals_list):
        docs = self.env['stock.disassembly'].browse([v['disassembly_id'] for v in vals_list if v.get('disassembly_id')])
        if any(doc.state != 'draft' for doc in docs):
            raise UserError(self.env._("You can only add lines to a draft disassembly."))
        return super().create(vals_list)

    def write(self, vals):
        # move_id is written by the confirmation itself (document still draft at that moment)
        if set(vals) - {'move_id', 'sequence'}:
            self._check_parent_is_draft()
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_done(self):
        if any(line.disassembly_id.state in ('done', 'reversed') for line in self):
            raise UserError(self.env._("You cannot delete lines of a processed disassembly."))
