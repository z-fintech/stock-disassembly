# Stock Disassembly (Cost-Controlled) — Odoo 20

The installable Odoo module is in `stock_disassembly/` at the repository root.  
Use branch `20.0` for **Odoo 20**.

**Stock Disassembly** lets you break down a stocked product back into its Bill of Materials (BoM) components while keeping your inventory valuation and accounting 100% balanced (**Value Out = Value In**, zero valuation gap).

---

## Key Features

- **Dedicated Inventory Menu**: **Inventory → Operations → Disassembly**
- **BoM-Based Cost Split**: Uses a **Disassembly Cost** weight on each BoM line (or the component's current cost if empty) to distribute the product's actual stock value (**AVCO** / **FIFO**) across its components.
- **Zero Valuation Gap**: Any rounding difference goes to the last line so the total allocated cost always matches the disassembled product's value.
- **Standard Stock Moves & Accounting**: Creates standard stock moves via `Virtual Locations / Disassembly` and optional journal entries (**Create Journal Entries** toggle).
- **Safe Reversal**: Inventory Managers can reverse a completed disassembly cleanly.
- **Traceability & Controls**: Lot/serial tracking, negative-stock prevention, multi-company support, chatter history, and valuation replay support.

---

## Quick Walkthrough

1. **Open Disassembly**: Go to **Inventory → Operations → Disassembly**.
   ![Disassembly Menu](stock_disassembly/static/description/01_disassembly_menu.png)

2. **Set BoM Cost Weights**: Set the **Disassembly Cost** weight on your BoM component lines under **Manufacturing → Products → Bills of Materials**.
   ![BoM Reference Cost](stock_disassembly/static/description/02_bom_reference_cost.png)

3. **Create & Confirm**: Select the product, quantity, and locations, check the cost split (**Difference = 0.00**), and click **Confirm Disassembly**.
   ![Disassembly Form](stock_disassembly/static/description/03_disassembly_form.png)

4. **Check Moves & Entries**: Open **Stock Moves** and **Journal Entries** from the smart buttons to verify the balanced moves.
   ![Stock Moves](stock_disassembly/static/description/04_stock_moves.png)

---

For full module details and setup notes, see [`stock_disassembly/README.md`](stock_disassembly/README.md).

- **Author**: Karam Abou Zeina — Zeina for Financial Technology (https://z-fin.tech)
- **Support**: info@z-fin.tech
- **License**: LGPL-3
