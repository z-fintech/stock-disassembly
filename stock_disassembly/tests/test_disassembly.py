from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install', 'stock_disassembly')
class TestStockDisassembly(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.currency = cls.company.currency_id
        cls.warehouse = cls.env['stock.warehouse'].search([('company_id', '=', cls.company.id)], limit=1)
        cls.stock = cls.warehouse.lot_stock_id
        cls.stock_b = cls.env['stock.location'].create({
            'name': 'Shelf B', 'usage': 'internal', 'location_id': cls.stock.id})
        Account = cls.env['account.account']
        cls.acc_big = Account.create({'code': '110991', 'name': 'Stock big', 'account_type': 'asset_current'})
        cls.acc_comp = Account.create({'code': '110992', 'name': 'Stock comp', 'account_type': 'asset_current'})
        cls.acc_clear = Account.create({'code': '110993', 'name': 'Disassembly clearing', 'account_type': 'asset_current'})
        Category = cls.env['product.category']
        cls.cat_big = Category.create({
            'name': 'Big avco', 'property_cost_method': 'average', 'property_valuation': 'real_time',
            'property_stock_valuation_account_id': cls.acc_big.id})
        cls.cat_big_fifo = Category.create({
            'name': 'Big fifo', 'property_cost_method': 'fifo', 'property_valuation': 'real_time',
            'property_stock_valuation_account_id': cls.acc_big.id})
        cls.cat_comp = Category.create({
            'name': 'Comp avco', 'property_cost_method': 'average', 'property_valuation': 'real_time',
            'property_stock_valuation_account_id': cls.acc_comp.id})
        cls.cat_std = Category.create({
            'name': 'Std', 'property_cost_method': 'standard', 'property_valuation': 'real_time'})
        cls.virtual = cls.env['stock.location']._get_disassembly_location(cls.company)
        cls.virtual.valuation_account_id = cls.acc_clear

        cls.big = cls._product('Big', cls.cat_big)
        cls.c1 = cls._product('C1', cls.cat_comp)
        cls.c2 = cls._product('C2', cls.cat_comp)
        cls.c3 = cls._product('C3', cls.cat_comp)
        cls.bom = cls._bom(cls.big, [(cls.c1, 1, 50.0), (cls.c2, 2, 20.0), (cls.c3, 1, 10.0)])

    @classmethod
    def _product(cls, name, categ, tracking=False):
        return cls.env['product.product'].create({
            'name': name, 'is_storable': True, 'type': 'consu', 'categ_id': categ.id, 'tracking': tracking})

    @classmethod
    def _bom(cls, product, lines):
        return cls.env['mrp.bom'].create({
            'product_tmpl_id': product.product_tmpl_id.id, 'product_id': product.id, 'product_qty': 1.0,
            'type': 'normal',
            'bom_line_ids': [Command.create({'product_id': p.id, 'product_qty': q, 'disassembly_unit_cost': c})
                             for p, q, c in lines]})

    def _receive(self, product, qty, price, location=None):
        product.standard_price = price
        picking = self.env['stock.picking'].create({
            'picking_type_id': self.warehouse.in_type_id.id,
            'location_id': self.env.ref('stock.stock_location_suppliers').id,
            'location_dest_id': (location or self.stock).id,
            'move_ids': [Command.create({
                'product_id': product.id, 'product_uom_qty': qty, 'uom_id': product.uom_id.id,
                'location_id': self.env.ref('stock.stock_location_suppliers').id,
                'location_dest_id': (location or self.stock).id})],
        })
        picking.action_confirm()
        picking.move_ids.quantity = qty
        picking.move_ids.picked = True
        picking.button_validate()
        return picking.move_ids

    def _qty(self, product, location=None):
        return self.env['stock.quant']._get_available_quantity(product, location or self.stock)

    def _new_doc(self, product=None, qty=2.0, **kw):
        form = Form(self.env['stock.disassembly'])
        form.product_id = product or self.big
        form.product_qty = qty
        for k, v in kw.items():
            setattr(form, k, v)
        return form.save()

    def _balance(self, account, moves):
        lines = self.env['account.move.line'].search([
            ('account_id', '=', account.id), ('stock_move_id', 'in', moves.ids), ('parent_state', '=', 'posted')])
        return self.currency.round(sum(lines.mapped('balance')))

    # ------------------------------------------------------------------
    def test_01_avco_flow_exact_cost_and_accounting(self):
        self._receive(self.big, 10, 100.0)
        doc = self._new_doc(qty=2.0)
        self.assertEqual(doc.bom_id, self.bom)
        self.assertEqual(len(doc.line_ids), 3)
        self.assertEqual(doc.expected_value, 200.0)
        self.assertEqual(doc.lines_value, 200.0)
        self.assertEqual(doc.value_difference, 0.0)
        self.assertEqual(sorted(doc.line_ids.mapped('cost')), [20.0, 80.0, 100.0])
        doc.action_confirm()
        self.assertEqual(doc.state, 'done')
        self.assertEqual(self._qty(self.big), 8.0)
        self.assertEqual(self._qty(self.c1), 2.0)
        self.assertEqual(self._qty(self.c2), 4.0)
        self.assertEqual(self._qty(self.c3), 2.0)
        self.assertEqual(doc.source_value, 200.0)
        self.assertEqual(doc.components_value, 200.0)
        self.assertEqual(doc.valuation_gap, 0.0)
        for line in doc.line_ids:
            self.assertEqual(line.move_id.value, line.cost)
            self.assertEqual(line.move_id.state, 'done')
        self.assertAlmostEqual(self.c1.standard_price, 50.0)
        self.assertAlmostEqual(self.big.standard_price, 100.0)
        # accounting: big stock account -200, component account +200, clearing nets to zero
        moves = doc.move_ids
        self.assertEqual(self._balance(self.acc_big, moves), -200.0)
        self.assertEqual(self._balance(self.acc_comp, moves), 200.0)
        self.assertEqual(self._balance(self.acc_clear, moves), 0.0)
        for am in doc.account_move_ids:
            self.assertEqual(am.state, 'posted')

    def test_02_rounding_is_plugged_on_last_line(self):
        self._receive(self.big, 10, 100.0)
        odd = self._bom_odd = self._product('BigOdd', self.cat_big)
        self._receive(odd, 3, 10.0)
        self._bom(odd, [(self.c1, 1, 1.0), (self.c2, 1, 1.0), (self.c3, 1, 1.0)])
        doc = self._new_doc(product=odd, qty=1.0)
        self.assertEqual(doc.expected_value, 10.0)
        self.assertEqual(sum(doc.line_ids.mapped('cost')), 10.0)   # 3.33 + 3.33 + 3.34
        doc.action_confirm()
        self.assertEqual(doc.valuation_gap, 0.0)
        self.assertEqual(doc.components_value, 10.0)

    def test_03_wrong_manual_allocation_is_refused(self):
        self._receive(self.big, 10, 100.0)
        doc = self._new_doc(qty=2.0)
        doc.line_ids[0].cost += 0.01
        with self.assertRaises(UserError):
            doc.action_confirm()
        doc.line_ids[0].cost -= 0.02
        with self.assertRaises(UserError):
            doc.action_confirm()
        self.assertEqual(doc.state, 'draft')
        self.assertFalse(doc.move_ids)
        # a valid manual re-allocation is accepted
        doc.line_ids[0].cost += 0.01
        doc.line_ids[1].cost += 10.0
        doc.line_ids[2].cost -= 10.0
        doc.action_confirm()
        self.assertEqual(sorted(doc.line_ids.mapped('move_id.value')), [10.0, 90.0, 100.01 - 0.01])
        self.assertEqual(doc.valuation_gap, 0.0)

    def test_04_no_negative_stock(self):
        self._receive(self.big, 1, 100.0)
        doc = self._new_doc(qty=2.0)
        with self.assertRaises(UserError):
            doc.action_confirm()
        self.assertEqual(doc.state, 'draft')
        self.assertEqual(self._qty(self.big), 1.0)

    def test_05_reverse_restores_stock_and_value(self):
        self._receive(self.big, 10, 100.0)
        doc = self._new_doc(qty=2.0)
        doc.action_confirm()
        doc.action_reverse()
        self.assertEqual(doc.state, 'reversed')
        self.assertEqual(self._qty(self.big), 10.0)
        for comp in (self.c1, self.c2, self.c3):
            self.assertEqual(self._qty(comp), 0.0)
        self.assertEqual(doc.valuation_gap, 0.0)
        self.assertEqual(self._balance(self.acc_big, doc.move_ids), 0.0)
        self.assertEqual(self._balance(self.acc_comp, doc.move_ids), 0.0)
        self.assertEqual(self._balance(self.acc_clear, doc.move_ids), 0.0)
        self.assertAlmostEqual(self.big.standard_price, 100.0)
        with self.assertRaises(UserError):
            doc.unlink()

    def test_06_standard_cost_is_refused(self):
        std = self._product('Std big', self.cat_std)
        self._bom(std, [(self.c1, 1, 1.0)])
        self._receive(std, 5, 10.0)
        doc = self._new_doc(product=std, qty=1.0)
        with self.assertRaises(UserError):
            doc.action_confirm()

    def test_07_later_cost_change_keeps_disassembly_balanced(self):
        receipt = self._receive(self.big, 10, 100.0)
        doc = self._new_doc(qty=2.0)
        doc.action_confirm()
        self.assertEqual(doc.components_value, 200.0)
        receipt.value_manual = 1200.0      # unit cost goes 100 -> 120 retroactively
        doc.invalidate_recordset()
        self.assertEqual(doc.source_value, 240.0)
        self.assertEqual(doc.components_value, 240.0)
        self.assertEqual(doc.valuation_gap, 0.0)
        self.assertEqual(self._balance(self.acc_clear, doc.move_ids), 0.0)

    def test_08_fifo_across_layers(self):
        fifo = self._product('Big fifo', self.cat_big_fifo)
        self._bom(fifo, [(self.c1, 1, 5.0), (self.c2, 3, 5.0)])
        self._receive(fifo, 3, 10.0)
        self._receive(fifo, 3, 20.0)
        doc = self._new_doc(product=fifo, qty=4.0)      # 3*10 + 1*20 = 50
        self.assertEqual(doc.expected_value, 50.0)
        doc.action_confirm()
        self.assertEqual(doc.source_value, 50.0)
        self.assertEqual(doc.components_value, 50.0)
        self.assertEqual(doc.valuation_gap, 0.0)

    def test_09_different_locations_and_multicompany_fields(self):
        self._receive(self.big, 5, 100.0, location=self.stock_b)
        doc = self._new_doc(qty=1.0, location_id=self.stock_b, location_dest_id=self.stock)
        doc.action_confirm()
        self.assertEqual(self._qty(self.big, self.stock_b), 4.0)
        self.assertEqual(self._qty(self.c1, self.stock), 1.0)
        self.assertEqual(doc.valuation_gap, 0.0)

    def test_10_lot_tracked_components(self):
        lot_big = self._product('Big lot', self.cat_big, tracking='lot')
        comp_lot = self._product('Comp lot', self.cat_comp, tracking='lot')
        self._bom(lot_big, [(comp_lot, 2, 10.0), (self.c1, 1, 10.0)])
        lot = self.env['stock.lot'].create({'name': 'LB1', 'product_id': lot_big.id})
        clot = self.env['stock.lot'].create({'name': 'LC1', 'product_id': comp_lot.id})
        lot_big.standard_price = 40.0
        quant = self.env['stock.quant'].with_context(inventory_mode=True).create({
            'product_id': lot_big.id, 'location_id': self.stock.id, 'inventory_quantity': 5, 'lot_id': lot.id})
        quant.action_apply_inventory()
        doc = self.env['stock.disassembly'].create({
            'product_id': lot_big.id, 'bom_id': lot_big.bom_ids[:1].id, 'product_qty': 2.0,
            'location_id': self.stock.id, 'location_dest_id': self.stock.id})
        doc.action_reload_bom()
        self.assertEqual(doc.expected_value, 80.0)
        self.assertEqual(doc.lines_value, 80.0)
        with self.assertRaises(UserError):          # lot of the big product missing
            doc.action_confirm()
        doc.lot_id = lot
        with self.assertRaises(UserError):          # lot of the tracked component missing
            doc.action_confirm()
        doc.line_ids.filtered(lambda l: l.product_id == comp_lot).lot_id = clot
        doc.action_confirm()
        self.assertEqual(doc.state, 'done')
        self.assertEqual(doc.valuation_gap, 0.0)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(comp_lot, self.stock, lot_id=clot), 4.0)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(lot_big, self.stock, lot_id=lot), 3.0)

    def test_20_journal_entries_are_optional(self):
        self._receive(self.big, 10, 100.0)
        doc = self._new_doc(qty=2.0)
        doc.create_journal_entries = False
        doc.action_confirm()
        self.assertEqual(doc.state, 'done')
        self.assertFalse(doc.account_move_ids)
        self.assertEqual(doc.valuation_gap, 0.0)
        self.assertEqual(doc.components_value, 200.0)
        self.assertEqual(self._qty(self.c1), 2.0)

    def test_21_moves_action_shows_all_moves(self):
        self._receive(self.big, 10, 100.0)
        doc = self._new_doc(qty=1.0)
        doc.action_confirm()
        action = doc.action_view_moves()
        moves = self.env['stock.move'].search(action['domain'])
        self.assertEqual(len(moves), 4)   # 1 product out + 3 components in
        self.assertEqual(set(moves.mapped('disassembly_role')), {'source_out', 'component_in'})
