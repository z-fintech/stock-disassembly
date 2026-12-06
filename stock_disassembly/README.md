# Stock Disassembly (Cost-Controlled) — Odoo 20

**Stock Disassembly** lets you break down a stocked product back into its Bill of Materials (BoM) components while keeping your inventory value and accounting 100% balanced.

The total cost of the disassembled product (**AVCO** or **FIFO**) is split across the received components so that **Value Out = Value In** — no artificial profit or loss is ever created.

---

## Key Features

- **Easy Inventory Workflow**: New **Disassembly** menu under **Inventory → Operations → Disassembly**.
- **BoM-Based Component Loading**: Automatically loads components from the product's normal Bill of Materials and scales quantities to the amount you disassemble.
- **Fair & Exact Cost Split**:
  - Add a **Disassembly Cost** weight on each BoM line (if left empty, Odoo uses the component's current cost).
  - The module splits the product's actual stock value across components proportionally.
  - Any rounding cent goes to the last line so the **Valuation Gap is always 0**.
  - You can manually adjust **Allocated Cost** on draft lines before confirming, as long as the total matches the disassembled product's value.
- **Standard Stock Moves & Accounting**:
  - Uses a per-company clearing location (`Virtual Locations / Disassembly`).
  - Generates standard stock moves and journal entries through Odoo's valuation engine.
  - Optional **Create Journal Entries** checkbox per document (checked by default).
- **Safe Reversal**: Inventory Managers can **Reverse** a completed disassembly to take components back out and return the main product to stock without any valuation gap.
- **Full Traceability**:
  - Lot and Serial Number tracking support.
  - Strict stock availability checks (prevents negative stock).
  - Multi-company support (Company field is shown automatically when multiple companies exist).
  - Chatter history and smart buttons for **Stock Moves** and **Journal Entries**.
  - Automatic rebalancing if a receipt cost is updated later (valuation replay).

---

## Requirements

- **Odoo Version**: `20.0`
- **Dependencies**: `mrp_account`, `mail` (Inventory, Manufacturing BoM, and Accounting)
- **Product Setup**: Both the main product and its components must be **Storable** products using **AVCO** (Average Cost) or **FIFO** costing. (*Standard Price is not allowed because exact cost transfer is required.*)

---

## How It Works (Step by Step)

### 1. Open Disassembly from Inventory
Go to **Inventory → Operations → Disassembly** to view or create disassembly orders.

![Disassembly Menu](static/description/01_disassembly_menu.png)

### 2. Set Reference Cost Weights on the BoM
Open **Manufacturing → Products → Bills of Materials**, open your product's BoM, and enter the **Disassembly Cost** on each component line.
- This value acts as a **weight** (ratio) to decide how much of the main product's cost goes to each component.
- Example: if the weights are `10`, `50`, and `40` (total `100`), the components receive `10%`, `50%`, and `40%` of the disassembled product's actual cost.

![BoM Reference Cost](static/description/02_bom_reference_cost.png)

### 3. Create & Confirm a Disassembly Order
1. Select the **Product to Disassemble** (its BoM and component lines load automatically).
2. Enter the **Quantity** to disassemble, **Source Location**, and **Destination Location**.
3. Check the **Allocated Cost**, **Unit Cost**, and **Cost %** on each component line (or click **Distribute Cost** / **Reload from BoM** if needed).
4. Make sure **Difference** is `0.00`, then click **Confirm Disassembly**.

![Disassembly Form](static/description/03_disassembly_form.png)

### 4. Review Stock Moves & Journal Entries
Once confirmed:
- Use the **Stock Moves** smart button to see the outgoing move of the main product (`From Source → Disassembly`) and incoming moves of the components (`From Disassembly → Destination`).
- Use the **Journal Entries** smart button to inspect the accounting entries (when **Create Journal Entries** is enabled).
- If needed, an Inventory Manager can click **Reverse** to undo the operation.

![Stock Moves](static/description/04_stock_moves.png)

---

## Installation

1. Copy the `stock_disassembly` folder into your Odoo 20 addons path (or connect this repository in **Odoo.sh**).
2. Restart the Odoo server.
3. Go to **Apps → Update Apps List**, search for **Stock Disassembly (Cost-Controlled)**, and click **Install**.
4. *(Optional)* Only if your company does not have a Production Cost or Stock Valuation account configured by default: set a **Stock Valuation Account** on `Virtual Locations / Disassembly`.

---

## Good to Know

- **Document Date**: Automatically set to the exact confirmation date/time when confirmed.
- **Serial-Tracked Products**: Disassemble serial-tracked main products 1 unit at a time; for serial-tracked components, use one line per unit with quantity `1`.
- **Optional Journal Entries**: If **Create Journal Entries** is unchecked, stock moves and inventory valuation are recorded without creating accounting journal entries.
- **Reversal Value**: Reversing returns the main product at the *current* stock value of the components (so no gain or loss is created).

---

## Author & Support

- **Author**: Karam Abou Zeina — Zeina for Financial Technology
- **Website**: https://z-fin.tech
- **Support**: info@z-fin.tech
- **License**: LGPL-3
