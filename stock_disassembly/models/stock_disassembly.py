from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

PROTECTED_FIELDS = {
    'product_id', 'bom_id', 'product_qty', 'lot_id', 'location_id', 'location_dest_id',
    'company_id', 'date', 'create_journal_entries',
}


class StockDisassembly(models.Model):
    _name = 'stock.disassembly'
    _description = 'Stock Disassembly'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    # ------------------------------------------------------------------
    # Fields
    # ------------------------------------------------------------------
    name = fields.Char('Reference', default='New', copy=False, readonly=True, index=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('done', 'Done'),
        ('reversed', 'Reversed'),
        ('cancel', 'Cancelled'),
    ], default='draft', required=True, copy=False, tracking=True, index=True)
    company_id = fields.Many2one('res.company', required=True, index=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    is_multi_company = fields.Boolean(compute='_compute_is_multi_company')
    create_journal_entries = fields.Boolean(
        'Create Journal Entries', default=True, copy=False, tracking=True,
        help="If checked, the stock valuation journal entries of the disassembly are generated "
             "(product leaves the valuation account, components enter theirs). If unchecked, only "
             "the stock moves and the stock valuation are recorded, with NO accounting entry: "
             "the general ledger will then differ from the inventory valuation.")
    date = fields.Datetime('Date', default=fields.Datetime.now, required=True, copy=False, readonly=True,
                           help="Set automatically when the disassembly is confirmed (stock moves are dated at confirmation).")
    user_id = fields.Many2one('res.users', string='Responsible', default=lambda self: self.env.user,
                              tracking=True)
    note = fields.Text('Notes')

    product_id = fields.Many2one(
        'product.product', string='Product to Disassemble', required=True, tracking=True,
        check_company=True, domain="[('is_storable', '=', True)]")
    tracking = fields.Selection(related='product_id.tracking')
    uom_id = fields.Many2one(related='product_id.uom_id', string='Unit')
    bom_id = fields.Many2one(
        'mrp.bom', string='Bill of Materials', check_company=True, tracking=True,
        domain="[('type', '=', 'normal'),"
               " '|', ('product_id', '=', product_id),"
               " '&', ('product_id', '=', False), ('product_tmpl_id', '=', product_tmpl_id)]")
    product_tmpl_id = fields.Many2one(related='product_id.product_tmpl_id')
    product_qty = fields.Float('Quantity', digits='Product Unit', required=True, default=1.0, tracking=True)
    lot_id = fields.Many2one('stock.lot', string='Lot/Serial', check_company=True,
                             domain="[('product_id', '=', product_id)]")
    location_id = fields.Many2one(
        'stock.location', string='Source Location', required=True, check_company=True, tracking=True,
        domain="[('usage', '=', 'internal')]", default=lambda self: self._default_location(),
        help="Location from which the disassembled product is taken.")
    location_dest_id = fields.Many2one(
        'stock.location', string='Destination Location', required=True, check_company=True, tracking=True,
        domain="[('usage', '=', 'internal')]", default=lambda self: self._default_location(),
        help="Location where the components are received.")
    line_ids = fields.One2many('stock.disassembly.line', 'disassembly_id', string='Components', copy=True)
    move_ids = fields.One2many('stock.move', 'disassembly_id', string='Stock Moves', readonly=True)
    out_move_id = fields.Many2one('stock.move', compute='_compute_out_move_id')
    account_move_ids = fields.Many2many('account.move', compute='_compute_account_move_ids',
                                        string='Journal Entries')

    # cost control
    expected_value = fields.Monetary('Value of the Disassembled Product', currency_field='currency_id',
                                     compute='_compute_expected_value',
                                     help="Value Odoo will take out of stock for the disassembled product, "
                                          "according to its cost method (before confirmation: estimated).")
    lines_value = fields.Monetary('Total Allocated to Components', currency_field='currency_id',
                                  compute='_compute_lines_value')
    value_difference = fields.Monetary('Difference', currency_field='currency_id',
                                       compute='_compute_value_difference')
    source_value = fields.Monetary('Booked: Disassembled Product', currency_field='currency_id',
                                   compute='_compute_booked_values', store=True)
    components_value = fields.Monetary('Booked: Components', currency_field='currency_id',
                                       compute='_compute_booked_values', store=True)
    valuation_gap = fields.Monetary('Valuation Gap', currency_field='currency_id',
                                    compute='_compute_booked_values', store=True,
                                    help="Must always be zero: value out of stock minus value into stock.")

    # ------------------------------------------------------------------
    # Defaults / computes
    # ------------------------------------------------------------------
    @api.model
    def _default_location(self):
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1)
        return warehouse.lot_stock_id

    def _compute_is_multi_company(self):
        multi = self.env['res.company'].sudo().search_count([], limit=2) > 1
        for doc in self:
            doc.is_multi_company = multi

    @api.depends('move_ids.disassembly_role')
    def _compute_out_move_id(self):
        for doc in self:
            doc.out_move_id = doc.move_ids.filtered(lambda m: m.disassembly_role == 'source_out')[:1]

    def _compute_account_move_ids(self):
        for doc in self:
            doc.account_move_ids = doc.sudo().move_ids.account_move_id

    @api.depends('product_id', 'product_qty', 'lot_id', 'company_id', 'state',
                 'move_ids.value', 'move_ids.state', 'move_ids.disassembly_role')
    def _compute_expected_value(self):
        for doc in self:
            if doc.state in ('done', 'reversed') and doc.out_move_id and doc.out_move_id.state == 'done':
                doc.expected_value = -doc.out_move_id.value
                continue
            doc.expected_value = doc._estimate_source_value()

    def _estimate_source_value(self):
        self.ensure_one()
        product = self.product_id.with_company(self.company_id)
        if not product or not self.product_qty:
            return 0.0
        if product.cost_method == 'fifo':
            value = product._get_fifo_value(self.product_qty, lot=self.lot_id if product.lot_valuated else None)
        elif product.lot_valuated and self.lot_id:
            value = self.lot_id.with_company(self.company_id).standard_price * self.product_qty
        else:
            value = product.standard_price * self.product_qty
        return self.currency_id.round(value)

    @api.depends('line_ids.cost')
    def _compute_lines_value(self):
        for doc in self:
            doc.lines_value = doc.currency_id.round(sum(doc.line_ids.mapped('cost')))

    @api.depends('lines_value', 'expected_value')
    def _compute_value_difference(self):
        for doc in self:
            doc.value_difference = doc.currency_id.round(doc.lines_value - doc.expected_value)

    @api.depends('move_ids.value', 'move_ids.state', 'move_ids.disassembly_role')
    def _compute_booked_values(self):
        for doc in self:
            moves = doc.move_ids.filtered(lambda m: m.state == 'done')
            by_role = lambda role: moves.filtered(lambda m: m.disassembly_role == role)  # noqa: E731
            src_out = -sum(by_role('source_out').mapped('value'))
            comp_in = sum(by_role('component_in').mapped('value'))
            comp_out = -sum(by_role('component_out').mapped('value'))
            src_in = sum(by_role('source_in').mapped('value'))
            doc.source_value = src_out
            doc.components_value = comp_in
            doc.valuation_gap = doc.currency_id.round(abs(comp_in - src_out) + abs(src_in - comp_out))

    # ------------------------------------------------------------------
    # BoM loading and cost distribution
    # ------------------------------------------------------------------
    @api.onchange('product_id')
    def _onchange_product_id(self):
        for doc in self:
            doc.lot_id = False
            bom = self.env['mrp.bom']
            if doc.product_id:
                bom = self.env['mrp.bom']._bom_find(
                    doc.product_id, company_id=doc.company_id.id, bom_type='normal')[doc.product_id]
            doc.bom_id = bom

    @api.onchange('product_id', 'bom_id', 'product_qty', 'lot_id')
    def _onchange_load_lines(self):
        for doc in self:
            if doc.state != 'draft':
                continue
            commands = [Command.clear()]
            commands += [Command.create(vals) for vals in doc._prepare_lines_vals()]
            doc.line_ids = commands
            doc._distribute_cost()

    def _bom_line_quantity(self, bom_line):
        """Quantity (in the component's own unit) of ``bom_line`` for this disassembly."""
        self.ensure_one()
        bom = self.bom_id
        bom_qty = bom.uom_id._compute_quantity(bom.product_qty, self.product_id.uom_id)
        factor = self.product_qty / bom_qty if bom_qty else 0.0
        component = bom_line.product_id
        return bom_line.uom_id._compute_quantity(bom_line.product_qty * factor, component.uom_id)

    def _prepare_lines_vals(self):
        """Component lines from the BoM, scaled to the quantity to disassemble."""
        self.ensure_one()
        bom = self.bom_id
        if not bom or not self.product_id or not self.product_qty:
            return []
        vals_list = []
        for bom_line in bom.bom_line_ids:
            component = bom_line.product_id
            if not component.is_storable or bom_line._skip_bom_line(self.product_id):
                continue
            ratio = bom_line.uom_id._compute_quantity(1.0, component.uom_id)
            ref_cost = bom_line.disassembly_unit_cost / ratio if ratio else 0.0
            if not ref_cost:
                ref_cost = component.with_company(self.company_id).standard_price
            vals_list.append({
                'sequence': bom_line.sequence,
                'bom_line_id': bom_line.id,
                'product_id': component.id,
                'quantity': self._bom_line_quantity(bom_line),
                'reference_cost': ref_cost,
                'cost': 0.0,
            })
        return vals_list

    def _allocate(self, total, weights):
        """Split ``total`` over ``weights``; the result sums EXACTLY to ``total``
        (currency-rounded): the rounding difference goes to the last line."""
        self.ensure_one()
        currency = self.currency_id
        total = currency.round(total)
        if not weights:
            return []
        weight_sum = sum(weights)
        if currency.is_zero(weight_sum):
            weights, weight_sum = [1.0] * len(weights), float(len(weights))
        amounts, allocated = [], 0.0
        for weight in weights[:-1]:
            amount = currency.round(total * weight / weight_sum)
            amounts.append(amount)
            allocated += amount
        amounts.append(currency.round(total - allocated))
        return amounts

    def _distribute_cost(self):
        """Distribute the value of the disassembled product over the lines, by
        reference cost x quantity (quantity alone if no reference cost at all)."""
        for doc in self:
            lines = doc.line_ids.sorted(key=lambda l: (l.sequence, l.id or 0))
            if not lines:
                continue
            weights = [line.reference_cost * line.quantity for line in lines]
            if doc.currency_id.is_zero(sum(weights)):
                weights = [line.quantity for line in lines]
            for line, amount in zip(lines, doc._allocate(doc.expected_value, weights)):
                line.cost = amount

    def action_distribute(self):
        for doc in self:
            if doc.state != 'draft':
                raise UserError(self.env._("Only draft disassemblies can be redistributed."))
            doc._distribute_cost()

    def action_reload_bom(self):
        for doc in self:
            if doc.state != 'draft':
                raise UserError(self.env._("Only draft disassemblies can be reloaded."))
            doc.line_ids.unlink()
            doc.write({'line_ids': [Command.create(v) for v in doc._prepare_lines_vals()]})
            doc._distribute_cost()

    # ------------------------------------------------------------------
    # Values used by the valuation hooks (stock.move)
    # ------------------------------------------------------------------
    def _get_component_values(self):
        """{line_id: value} for the component moves. Always sums to the CURRENT value
        of the disassembled product, even after a later valuation replay."""
        self.ensure_one()
        currency = self.currency_id
        lines = self.line_ids.sorted(key=lambda l: (l.sequence, l.id))
        base = currency.round(sum(lines.mapped('cost')))
        out = self.out_move_id
        total = currency.round(-out.value) if out and out.state == 'done' else base
        if currency.is_zero(total - base):
            return {line.id: currency.round(line.cost) for line in lines}
        weights = [line.cost for line in lines] if not currency.is_zero(base) else [line.quantity for line in lines]
        return {line.id: amount for line, amount in zip(lines, self._allocate(total, weights))}

    def _get_component_move_value_data(self, move, quantity):
        self.ensure_one()
        value = self._get_component_values().get(move.disassembly_line_id.id, 0.0)
        valued_qty = move._get_valued_qty()
        amount = value * quantity / valued_qty if valued_qty else 0.0
        return {
            'value': amount,
            'quantity': quantity,
            'description': self.env._('%(value)s allocated by %(doc)s',
                                      value=self.currency_id.format(amount), doc=self.display_name),
        }

    def _get_reversal_source_value_data(self, move, quantity):
        self.ensure_one()
        outs = self.move_ids.filtered(lambda m: m.disassembly_role == 'component_out' and m.state == 'done')
        value = -sum(outs.mapped('value'))
        valued_qty = move._get_valued_qty()
        amount = value * quantity / valued_qty if valued_qty else 0.0
        return {
            'value': amount,
            'quantity': quantity,
            'description': self.env._('%(value)s from the reversal of %(doc)s',
                                      value=self.currency_id.format(amount), doc=self.display_name),
        }

    # ------------------------------------------------------------------
    # Checks
    # ------------------------------------------------------------------
    def _check_products(self):
        self.ensure_one()
        products = self.product_id | self.line_ids.product_id
        for product in products.with_company(self.company_id):
            if not product.is_storable:
                raise UserError(self.env._("%s is not a storable product.", product.display_name))
            if product.cost_method not in ('average', 'fifo'):
                raise UserError(self.env._(
                    "%(product)s uses the '%(method)s' costing method. Disassembly needs AVCO or FIFO so the "
                    "cost can be transferred exactly to the components.",
                    product=product.display_name,
                    method=dict(product._fields['cost_method']._description_selection(self.env)).get(
                        product.cost_method, product.cost_method)))
        if self.product_id in self.line_ids.product_id:
            raise UserError(self.env._("The disassembled product cannot be one of its own components."))

    def _check_tracking(self):
        self.ensure_one()
        rounding = self.product_id.uom_id
        if self.product_id.tracking and not self.lot_id:
            raise UserError(self.env._("Please set the lot/serial number of %s.", self.product_id.display_name))
        if self.product_id.tracking == 'serial' and rounding.compare(self.product_qty, 1) != 0:
            raise UserError(self.env._("A serial-tracked product can only be disassembled one unit at a time."))
        for line in self.line_ids:
            if line.product_id.tracking and not line.lot_id:
                raise UserError(self.env._("Please set the lot/serial number of %s.", line.product_id.display_name))
            if line.product_id.tracking == 'serial' and line.uom_id.compare(line.quantity, 1) != 0:
                raise UserError(self.env._(
                    "%s is tracked by serial number: use one line per unit with quantity 1.",
                    line.product_id.display_name))

    def _check_availability(self, needs):
        """needs: list of (product, location, lot, qty). Never go negative."""
        Quant = self.env['stock.quant'].sudo()
        for product, location, lot, qty in needs:
            available = Quant._get_available_quantity(product, location, lot_id=lot or None, strict=False)
            if product.uom_id.compare(available, qty) < 0:
                raise UserError(self.env._(
                    "Not enough stock of %(product)s in %(location)s: %(available)s available, %(qty)s needed.",
                    product=product.display_name, location=location.display_name,
                    available=available, qty=qty))

    def _check_clearing_account(self, virtual):
        self.ensure_one()
        products = (self.product_id | self.line_ids.product_id).with_company(self.company_id)
        if self.create_journal_entries and any(p.valuation == 'real_time' for p in products) \
                and not virtual.valuation_account_id:
            raise UserError(self.env._(
                "The location '%s' has no Stock Valuation Account, so the journal entries could not be "
                "generated. Set one (a clearing account) on the location, then confirm again.",
                virtual.display_name))

    def _check_before_confirm(self):
        self.ensure_one()
        currency = self.currency_id
        if self.state != 'draft':
            raise UserError(self.env._("Only draft disassemblies can be confirmed."))
        if not self.line_ids:
            raise UserError(self.env._("Add at least one component line."))
        if self.product_id.uom_id.compare(self.product_qty, 0) <= 0:
            raise UserError(self.env._("The quantity to disassemble must be positive."))
        self._check_products()
        self._check_tracking()
        if currency.compare_amounts(self.lines_value, self.expected_value) != 0:
            raise UserError(self.env._(
                "The cost allocated to the components (%(lines)s) must be exactly the value of the "
                "disassembled product (%(expected)s). Difference: %(diff)s.\n"
                "Use the 'Distribute Cost' button or adjust the line costs.",
                lines=currency.format(self.lines_value), expected=currency.format(self.expected_value),
                diff=currency.format(self.value_difference)))
        needs = [(self.product_id, self.location_id, self.lot_id, self.product_qty)]
        self._check_availability(needs)

    # ------------------------------------------------------------------
    # Moves
    # ------------------------------------------------------------------
    def _prepare_move_vals(self, product, qty, location, location_dest, role, line=None):
        self.ensure_one()
        return {
            'product_id': product.id,
            'product_uom_qty': qty,
            'uom_id': product.uom_id.id,
            'location_id': location.id,
            'location_dest_id': location_dest.id,
            'company_id': self.company_id.id,
            'date': fields.Datetime.now(),
            'origin': self.name,
            'reference': self.name,
            'procure_method': 'make_to_stock',
            'warehouse_id': (location_dest.warehouse_id or location.warehouse_id).id,
            'disassembly_id': self.id,
            'disassembly_role': role,
            'disassembly_line_id': line.id if line else False,
        }

    def _set_move_quantity(self, move, qty, lot, outgoing):
        """Fill the move line(s) of ``move`` with the exact quantity (and lot if any)."""
        if outgoing and not lot:
            move._action_assign()
            if move.uom_id.compare(move.quantity, qty) != 0:
                raise UserError(self.env._(
                    "Could not reserve %(qty)s of %(product)s in %(location)s.",
                    qty=qty, product=move.product_id.display_name, location=move.location_id.display_name))
        elif lot:
            move.move_line_ids.unlink()
            vals = move._prepare_move_line_vals(quantity=qty)
            vals['lot_id'] = lot.id
            self.env['stock.move.line'].create(vals)
        else:
            move.quantity = qty
        move.picked = True

    def _post_valuation_check(self, check_total=True):
        self.ensure_one()
        currency = self.currency_id
        done = self.move_ids.filtered(lambda m: m.state == 'done')
        src_out = -sum(done.filtered(lambda m: m.disassembly_role == 'source_out').mapped('value'))
        comp_in = sum(done.filtered(lambda m: m.disassembly_role == 'component_in').mapped('value'))
        if currency.compare_amounts(src_out, comp_in) != 0:
            raise UserError(self.env._(
                "Valuation integrity error on %(doc)s: value out of stock %(out)s, value into stock %(into)s. "
                "Nothing was booked.", doc=self.name, out=currency.format(src_out), into=currency.format(comp_in)))

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_confirm(self):
        for doc in self:
            doc._do_confirm()
        return True

    def _do_confirm(self):
        self.ensure_one()
        self._check_before_confirm()
        doc = self.sudo()
        virtual = self.env['stock.location']._get_disassembly_location(self.company_id)
        self._check_clearing_account(virtual)
        currency = self.currency_id
        Move = doc.env['stock.move']

        out_move = Move.create(doc._prepare_move_vals(
            doc.product_id, doc.product_qty, doc.location_id, virtual, 'source_out'))
        in_moves = Move
        for line in doc.line_ids.sorted(key=lambda l: (l.sequence, l.id)):
            move = Move.create(doc._prepare_move_vals(
                line.product_id, line.quantity, virtual, doc.location_dest_id, 'component_in', line))
            line.move_id = move
            in_moves |= move
        (out_move | in_moves)._action_confirm()

        # 1) the disassembled product leaves stock: Odoo values it (AVCO / FIFO)
        doc._set_move_quantity(out_move, doc.product_qty, doc.lot_id, outgoing=True)
        out_move._action_done()
        booked = currency.round(-out_move.value)
        # The component values are re-allocated by the valuation hook (_get_component_values)
        # to the REAL booked value, so a small rounding difference between the estimate and the
        # booked value (AVCO costs with many decimals) must not block the user. The integrity
        # of the whole document is still enforced by _post_valuation_check() below.

        # 2) the components enter stock with EXACTLY that value (valuation hook)
        for line in doc.line_ids:
            doc._set_move_quantity(line.move_id, line.quantity, line.lot_id, outgoing=False)
        in_moves._action_done()
        doc._post_valuation_check()
        doc.write({'state': 'done', 'date': out_move.date})
        self.message_post(body=self.env._(
            "Disassembly confirmed: %(qty)s %(uom)s of %(product)s taken out at %(value)s, distributed over %(n)s components.",
            qty=self.product_qty, uom=self.uom_id.name, product=self.product_id.display_name,
            value=currency.format(booked), n=len(self.line_ids)))

    def action_reverse(self):
        if not (self.env.su or self.env.user.has_group('stock.group_stock_manager')):
            raise AccessError(self.env._("Only Inventory Managers can reverse a disassembly."))
        for doc in self:
            doc._do_reverse()
        return True

    def _do_reverse(self):
        self.ensure_one()
        if self.state != 'done':
            raise UserError(self.env._("Only done disassemblies can be reversed."))
        doc = self.sudo()
        currency = self.currency_id
        virtual = self.env['stock.location']._get_disassembly_location(self.company_id)
        needs = [(l.product_id, doc.location_dest_id, l.lot_id, l.quantity) for l in doc.line_ids]
        # same product several times: aggregate the needs per product/lot
        agg = {}
        for product, location, lot, qty in needs:
            key = (product.id, lot.id if lot else False)
            agg[key] = (product, location, lot, agg.get(key, (0, 0, 0, 0.0))[3] + qty)
        self._check_availability(list(agg.values()))
        Move = doc.env['stock.move']
        out_moves = Move
        for line in doc.line_ids.sorted(key=lambda l: (l.sequence, l.id)):
            out_moves |= Move.create(doc._prepare_move_vals(
                line.product_id, line.quantity, doc.location_dest_id, virtual, 'component_out', line))
        in_move = Move.create(doc._prepare_move_vals(
            doc.product_id, doc.product_qty, virtual, doc.location_id, 'source_in'))
        (out_moves | in_move)._action_confirm()
        for move in out_moves:
            doc._set_move_quantity(move, move.product_uom_qty, move.disassembly_line_id.lot_id, outgoing=True)
        out_moves._action_done()
        doc._set_move_quantity(in_move, doc.product_qty, doc.lot_id, outgoing=False)
        in_move._action_done()
        gap = currency.round(abs(in_move.value + sum(out_moves.mapped('value'))))
        if not currency.is_zero(gap):
            raise UserError(self.env._("Valuation integrity error while reversing %s. Nothing was booked.", doc.name))
        doc.state = 'reversed'
        self.message_post(body=self.env._(
            "Disassembly reversed: %(product)s returned to stock at %(value)s.",
            product=self.product_id.display_name, value=currency.format(in_move.value)))

    def action_cancel(self):
        if any(doc.state != 'draft' for doc in self):
            raise UserError(self.env._("Only draft disassemblies can be cancelled. Reverse a done one instead."))
        self.write({'state': 'cancel'})

    def action_draft(self):
        if any(doc.state != 'cancel' for doc in self):
            raise UserError(self.env._("Only cancelled disassemblies can be set back to draft."))
        self.write({'state': 'draft'})

    def action_view_moves(self):
        """Stock moves of the document, with their path (from -> to), grouped by role."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Stock Moves'),
            'res_model': 'stock.move',
            'views': [(self.env.ref('stock_disassembly.stock_move_view_list_disassembly').id, 'list'),
                      (False, 'form')],
            'domain': [('disassembly_id', '=', self.id)],
            'context': {'group_by': 'disassembly_role', 'create': False},
        }

    def action_view_journal_entries(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Journal Entries'),
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.sudo().move_ids.account_move_id.ids)],
        }

    # ------------------------------------------------------------------
    # ORM
    # ------------------------------------------------------------------
    @api.constrains('product_qty')
    def _check_product_qty(self):
        for doc in self:
            if doc.product_qty <= 0:
                raise ValidationError(self.env._("The quantity to disassemble must be positive."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('stock.disassembly') or 'New'
        return super().create(vals_list)

    def write(self, vals):
        if PROTECTED_FIELDS & set(vals):
            if any(doc.state != 'draft' for doc in self):
                raise UserError(self.env._("You can only modify a draft disassembly."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_processed(self):
        if any(doc.state in ('done', 'reversed') for doc in self):
            raise UserError(self.env._("You cannot delete a processed disassembly. Reverse it instead."))
