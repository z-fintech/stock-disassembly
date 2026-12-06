from odoo import fields, models


class MrpBomLine(models.Model):
    _inherit = 'mrp.bom.line'

    disassembly_unit_cost = fields.Float(
        string='Disassembly Cost',
        digits='Product Price',
        help="Reference unit cost of this component (per unit of the line's product). "
             "It is only used as the weight to distribute the cost of the disassembled product "
             "over its components. It can be changed on every disassembly document. "
             "If empty, the component's current cost is used as weight.")
