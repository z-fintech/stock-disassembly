from odoo import fields, models


class StockMove(models.Model):
    _inherit = 'stock.move'

    disassembly_id = fields.Many2one('stock.disassembly', string='Disassembly', copy=False,
                                     index='btree_not_null', ondelete='restrict')
    disassembly_line_id = fields.Many2one('stock.disassembly.line', string='Disassembly Line',
                                          copy=False, index='btree_not_null', ondelete='restrict')
    disassembly_role = fields.Selection([
        ('source_out', 'Disassembled product (out)'),
        ('component_in', 'Component (in)'),
        ('component_out', 'Component (out, reversal)'),
        ('source_in', 'Disassembled product (in, reversal)'),
    ], string='Disassembly Role', copy=False)

    # ------------------------------------------------------------------
    # Valuation hook: same door mrp_account uses for manufactured goods
    # ------------------------------------------------------------------
    def _get_value_from_production(self, quantity):
        self.ensure_one()
        if self.disassembly_id and self.disassembly_role == 'component_in' and self.disassembly_line_id:
            return self.disassembly_id._get_component_move_value_data(self, quantity)
        if self.disassembly_id and self.disassembly_role == 'source_in':
            return self.disassembly_id._get_reversal_source_value_data(self, quantity)
        return super()._get_value_from_production(quantity)

    def _should_create_account_move(self):
        # Disassembly documents can opt out of journal entries (stock valuation is kept).
        self.ensure_one()
        if self.disassembly_id and not self.disassembly_id.create_journal_entries:
            return False
        return super()._should_create_account_move()

    def _set_value(self, recompute_date=None, skip_check=False):
        """When the value of a consumed move changes later on (valuation replay), re-value
        the dependent moves so the disassembly always stays balanced."""
        changed_moves = super()._set_value(recompute_date=recompute_date, skip_check=skip_check)
        if skip_check or not changed_moves or not isinstance(changed_moves, models.BaseModel):
            return changed_moves
        dependent = self.env['stock.move']
        for move in changed_moves.filtered('disassembly_id'):
            doc = move.disassembly_id
            if move.disassembly_role == 'source_out':
                dependent |= doc.move_ids.filtered(
                    lambda m: m.disassembly_role == 'component_in' and m.state == 'done')
            elif move.disassembly_role == 'component_out':
                dependent |= doc.move_ids.filtered(
                    lambda m: m.disassembly_role == 'source_in' and m.state == 'done')
        if dependent:
            dependent._set_value(recompute_date=min(dependent.mapped('date')))
        return changed_moves
