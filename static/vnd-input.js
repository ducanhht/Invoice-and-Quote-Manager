(() => {
    const format = digits => digits.replace(/^0+(?=\d)/, "").replace(/\B(?=(\d{3})+(?!\d))/g, ".");
    document.querySelectorAll("[data-vnd-input]").forEach(input => {
        let previous = input.value;
        input.addEventListener("beforeinput", event => {
            previous = input.value;
            const pos = input.selectionStart;
            if (pos !== input.selectionEnd) return;
            if (event.inputType === "deleteContentBackward" && input.value[pos - 1] === ".") {
                input.setSelectionRange(pos - 1, pos - 1);
            } else if (event.inputType === "deleteContentForward" && input.value[pos] === ".") {
                input.setSelectionRange(pos + 1, pos + 1);
            }
        });
        input.addEventListener("input", event => {
            if (!/^[\d.]*$/.test(input.value) ||
                (event.data && !/^(\d+|\d{1,3}(\.\d{3})+)$/.test(event.data))) {
                input.value = previous;
                return;
            }
            const right = input.value.slice(input.selectionStart).replace(/\./g, "").length;
            input.value = format(input.value.replace(/\./g, ""));
            let pos = input.value.length;
            for (let n = right; n > 0 && pos > 0;) {
                if (input.value[--pos] !== ".") n--;
            }
            input.setSelectionRange(pos, pos);
            previous = input.value;
        });
    });
})();
