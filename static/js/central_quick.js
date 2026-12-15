document.querySelectorAll('[data-quick-all]').forEach(function (b) {
  b.addEventListener('click', function () {
    var on = b.getAttribute('data-quick-all') === '1';
    document.querySelectorAll('[data-quick-g]').forEach(function (c) { c.checked = on; });
  });
});
