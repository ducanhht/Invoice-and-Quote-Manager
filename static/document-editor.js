function documentEditor(wordsUrl) {
    const data = id => JSON.parse(document.getElementById(id).textContent);
    const settings = data("editor-settings");
    const products = data("products-catalog-data");
    const catalog = new Map(products.map(p => [p.id, p]));
    let sequence = 0;
    let timer;

    // Percentages use hundredths. Quantities and VND are whole numbers.
    function hundredths(value) {
        const raw = String(value ?? "").trim();
        if (!raw || !/^(?:\d+(?:\.\d{0,2}0*)?|\.\d{1,2}0*)$/.test(raw)) return 0n;
        const normalized = raw.startsWith(".") ? "0" + raw : raw;
        const [wholePart, fraction = ""] = normalized.split(".");
        return BigInt(wholePart + fraction.slice(0, 2).padEnd(2, "0"));
    }
    function formatPercent(h) {
        if (h === null || h === undefined) return "theo dòng";
        const val = BigInt(h);
        const wholePart = val / 100n;
        const frac = val % 100n;
        if (frac === 0n) return `${wholePart}%`;
        return `${wholePart}.${frac.toString().padStart(2, "0").replace(/0+$/, "")}%`;
    }
    const whole = value => /^\d+(\.0+)?$/.test(value) ? BigInt(value.split(".")[0]) : 0n;
    const formatPrice = value => /^\d{1,18}$/.test(value) ? BigInt(value).toLocaleString("vi-VN") : value;
    return {
        ...settings, products, dirty: false, removed: null,
        rows: data("initial-rows-data").map(row => ({
            ...row,
            discount_percent: row.discount_percent ?? "0",
            key: ++sequence,
            original: row.product_id,
            originalPrice: row.unit_price,
            originalDiscount: row.discount_percent ?? "0",
        })),
        words: "",
        init() {
            this.$watch("totals.total.toString()", () => this.scheduleWords());
            this.scheduleWords();
        },
        removeRow(index) {
            this.removed = {index, row: this.rows.splice(index, 1)[0]};
            this.dirty = true;
        },
        undoRemove() {
            if (this.rows.length >= this.maxRows) return;
            this.rows.splice(this.removed.index, 0, this.removed.row);
            this.removed = null;
        },
        addRow() {
            if (this.rows.length >= this.maxRows) return;
            this.dirty = true;
            this.$nextTick(() => this.$root.querySelectorAll('select[name="item_product"]')[this.rows.length - 1]?.focus());
            this.rows.push({key: ++sequence, item_id: "", product_id: "", quantity: "1", unit_price: "0", discount_percent: "0"});
        },
        unit(row) {
            return (row.original === row.product_id && row.unit) || catalog.get(row.product_id)?.unit || "";
        },
        choose(row, id) {
            const product = catalog.get(id);
            if (id === row.original) {
                row.unit_price = row.originalPrice;
                row.discount_percent = row.originalDiscount;
            } else {
                row.unit_price = product?.unit_price || "0";
                row.discount_percent = product?.default_discount_percent || "0";
            }
        },
        formatPrice,
        formatPercent,
        skipPriceSeparator(event) {
            const input = event.target;
            const pos = input.selectionStart;
            if (pos !== input.selectionEnd) return;
            // Delete the adjacent digit instead of immediately restoring a deleted dot.
            if (event.inputType === "deleteContentBackward" && input.value[pos - 1] === ".") {
                input.setSelectionRange(pos - 1, pos - 1);
            } else if (event.inputType === "deleteContentForward" && input.value[pos] === ".") {
                input.setSelectionRange(pos + 1, pos + 1);
            }
        },
        editPrice(row, event) {
            if (this.locked || this.priceLocked) {
                event.target.value = formatPrice(row.unit_price);
                return;
            }
            const input = event.target;
            const value = input.value;
            // Accept plain digits or a pasted VND amount with complete thousands groups.
            if (/[^\d.]/.test(value) || (event.data && !/^(\d+|\d{1,3}(\.\d{3})+)$/.test(event.data))) {
                input.value = formatPrice(row.unit_price);
                input.setCustomValidity("Nhập số nguyên đồng, ví dụ 2200000 hoặc 2.200.000.");
                input.reportValidity();
                input.setCustomValidity("");
                return;
            }
            const right = value.slice(input.selectionStart).replaceAll(".", "").length;
            row.unit_price = value.replaceAll(".", "").replace(/^0+(?=\d)/, "");
            input.value = formatPrice(row.unit_price);
            // Preserve the number of digits to the right when grouping changes.
            let pos = input.value.length;
            for (let n = right; n > 0 && pos > 0;) {
                if (input.value[--pos] !== ".") n--;
            }
            input.setSelectionRange(pos, pos);
        },
        line(row) {
            return whole(row.quantity) * whole(row.unit_price);
        },
        get totals() {
            if (this.lockedTotals) {
                const {subtotal, discountPercent, discount, total} = this.lockedTotals;
                return {
                    subtotal: BigInt(subtotal),
                    discountPercent: discountPercent !== null && discountPercent !== undefined ? hundredths(discountPercent) : null,
                    discount: BigInt(discount),
                    total: BigInt(total),
                };
            }
            let subtotal = 0n;
            let weightedDiscountSum = 0n;
            for (const row of this.rows) {
                const lineSub = this.line(row);
                const rawPct = hundredths(row.discount_percent);
                const pct = rawPct > 10000n ? 10000n : rawPct;
                subtotal += lineSub;
                weightedDiscountSum += pct * lineSub;
            }
            const discountPercent = subtotal > 0n
                ? (2n * weightedDiscountSum + subtotal) / (2n * subtotal)
                : 0n;
            const discount = (subtotal * discountPercent + 5000n) / 10000n;
            return {subtotal, discountPercent, discount, total: subtotal - discount};
        },
        money(value) { return value.toLocaleString("vi-VN") + " ₫"; },
        scheduleWords() {
            clearTimeout(timer);
            this.words = "Đang tính…";
            const amount = this.totals.total;
            timer = setTimeout(async () => {
                try {
                    const response = await fetch(wordsUrl + "?amount=" + amount);
                    if (!response.ok || response.redirected) throw new Error();
                    const words = await response.text();
                    if (this.totals.total === amount) this.words = words;
                } catch {
                    if (this.totals.total === amount) this.words = "Không tải được số tiền bằng chữ.";
                }
            }, 180);
        },
    };
}
