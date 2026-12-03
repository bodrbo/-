(() => {
    const cabinet = document.querySelector('.client-cabinet');
    if (!cabinet || !window.fetch || !HTMLFormElement.prototype.requestSubmit) return;

    cabinet.classList.add('client-variants-enhanced');
    cabinet.addEventListener('change', (event) => {
        if (event.target.matches('[data-client-variant] input[name="variant_index"]')) {
            event.target.form.requestSubmit();
        }
    });

    // Partner cards have additional controls initialized on page load.
    // Let their forms use the normal redirect and restore the open card.
    if (document.body.classList.contains('client-dashboard-partner')) return;

    let saving = false;
    cabinet.addEventListener('submit', async (event) => {
        const form = event.target;
        if (!form.matches('[data-client-variant]')) return;
        event.preventDefault();
        if (saving) return;

        const card = form.closest('.order-card');
        const picker = form.closest('.client-work-variants');
        const payload = new FormData(form);
        const controls = cabinet.querySelectorAll(
            '[data-client-variant] input[type="radio"], .order-card .approve'
        );
        const error = form.querySelector('[data-variant-error]');
        error.hidden = true;
        saving = true;
        card.setAttribute('aria-busy', 'true');
        controls.forEach((control) => { control.disabled = true; });
        try {
            const response = await fetch(form.action, {method: 'POST', body: payload});
            if (!response.ok) throw new Error('Could not save variant');
            const page = new DOMParser().parseFromString(await response.text(), 'text/html');
            const updatedCard = page.getElementById(card.id);
            const updatedTotals = page.querySelector('[data-client-order-totals]');
            if (!updatedCard || !updatedTotals) throw new Error('Order missing from response');

            cabinet.querySelector('[data-client-order-totals]').replaceWith(updatedTotals);
            card.replaceWith(updatedCard);
            const updatedPicker = document.getElementById(picker.id);
            if (updatedPicker) {
                (updatedPicker.querySelector('input:checked') || updatedPicker.querySelector('summary'))
                    .focus({preventScroll: true});
            }
        } catch (failure) {
            form.querySelectorAll('input[type="radio"]').forEach((radio) => {
                radio.checked = radio.defaultChecked;
            });
            error.textContent = 'Не удалось сохранить выбор. Обновите страницу или попробуйте ещё раз.';
            error.hidden = false;
        } finally {
            controls.forEach((control) => { control.disabled = false; });
            card.removeAttribute('aria-busy');
            saving = false;
        }
    });
})();
