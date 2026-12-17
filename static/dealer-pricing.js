(function () {
  function number(value) {
    var parsed = Number(String(value == null ? '' : value).replace(/\s/g, '').replace(',', '.'));
    return Number.isFinite(parsed) ? parsed : 0;
  }

  function roundMoney(value) {
    return Math.round((value + Number.EPSILON * Math.max(1, Math.abs(value))) * 100) / 100;
  }

  function money(value) {
    return value.toLocaleString('ru-RU', {maximumFractionDigits: 2}) + ' ₽';
  }

  function netPrice(price, discount) {
    var base = roundMoney(Math.max(0, price));
    var value = Math.max(0, number(discount.value));
    var taken = discount.type === 'amount' ? Math.min(value, base) : base * Math.min(value, 100) / 100;
    return roundMoney(base - taken);
  }

  function discountFields(container, discount, label, onChange, submitAsItem) {
    var value = document.createElement('input');
    value.type = 'text';
    value.inputMode = 'decimal';
    value.placeholder = '0';
    value.setAttribute('aria-label', label);
    value.value = discount.value === 0 || discount.value == null ? '' : discount.value;
    var type = document.createElement('select');
    type.setAttribute('aria-label', 'Вид скидки: ' + label);
    type.add(new Option('%', 'percent'));
    type.add(new Option('₽', 'amount'));
    type.value = discount.type === 'amount' ? 'amount' : 'percent';
    if (submitAsItem) {
      value.name = 'item_discount_value[]';
      type.name = 'item_discount_type[]';
    }

    function current() {
      return {type: type.value, value: value.value};
    }
    value.addEventListener('input', onChange);
    type.addEventListener('change', onChange);
    container.classList.add('dealer-discount-fields');
    container.append(value, type);
    return current;
  }

  function itemDiscount(container, item, onChange) {
    return discountFields(container, {
      type: item.discount_type, value: item.discount_value
    }, 'Скидка за единицу', onChange, true);
  }

  function showTotals(subtotal) {
    subtotal = roundMoney(subtotal);
    var type = document.getElementById('discount_type').value;
    var value = Math.max(0, number(document.getElementById('discount_value').value));
    var discount = type === 'percent' ? subtotal * Math.min(value, 100) / 100 : Math.min(value, subtotal);
    var total = roundMoney(subtotal - discount);
    document.getElementById('dealerSubtotal').textContent = money(subtotal);
    document.getElementById('dealerDiscount').textContent = total < subtotal ? '−' + money(subtotal - total) : '0 ₽';
    document.getElementById('dealerTotal').textContent = money(total);
  }

  window.dealerPricing = {number: number, money: money, roundMoney: roundMoney, netPrice: netPrice,
    discountFields: discountFields, itemDiscount: itemDiscount, showTotals: showTotals};
})();
