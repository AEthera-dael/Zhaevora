/*
 * Shop front end.
 * Products, the account, the cart and orders all come from the Python API in /api/.
 * The written content (guides, policies, message templates) comes from content.js.
 */
(function () {
  'use strict';

  var content = window.SITE_CONTENT || { guides: [], policies: {}, messages: {} };
  var GUEST_BAG_KEY = 'scentfolio.guestBag';
  var PREVIEW_SESSION_KEY = 'scentfolio.previewSession';
  var MAX_ITEM_QUANTITY = 9999;
  var firstSessionCall = Promise.resolve(); // a form waits for this, see api()

  // Two pages share this script. The landing page (/) introduces the shop; the shop page
  // (/shop/) lists every perfume. Each page only has the elements it needs, so look them up
  // before use. <body data-page="shop"> marks the shop page.
  var isShopPage = document.body.getAttribute('data-page') === 'shop';
  var PAGE_SIZE = 24; // products shown at a time on the shop page
  var TYPE_CODES = ['edp', 'edt', 'oil', 'set', 'gift'];

  var state = {
    config: { name: 'Zhaevora', tagline: 'Perfume, sourced properly.', city: 'Lagos', whatsapp: '', email: '', announcement: '', free_delivery_threshold: 0, zones: [] },
    products: [],      // the products on screen in the shop
    cache: {},         // every product seen so far, by slug
    brands: [],        // every brand in the range, with its number of products
    types: [],         // every type in the range, with its number of products
    totalProducts: 0,  // the whole range
    matching: 0,       // how many products match the current filters
    category: 'all',
    brandFilter: [],
    query: '',
    minPrice: 0,
    maxPrice: 0,
    inStockOnly: false,
    sort: 'featured',
    user: null,
    previewSession: storedPreviewSession() || '',
    cart: [],
    zoneId: null,
    currentProduct: null,
    checkoutAfterAuth: false,
    addresses: [],      // saved delivery addresses
    profileTab: 'orders'
  };

  var activeDialog = null;
  var lastFocused = null;
  var afterClose = null; // what to show when the current dialog is closed
  var toastTimer = null;
  var searchTimer = null;
  var productsRequest = 0;
  var quantityQueue = {};   // product slug -> the newest quantity wanted while a request is on its way
  var detailsEdited = false; // true once the customer has typed in the name box
  var profileRequest = 0;    // counts profile loads, so an old reply cannot undo a newer change

  /* ---------- Small helpers ---------- */

  function $(selector, root) {
    return (root || document).querySelector(selector);
  }

  function $$(selector, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(selector));
  }

  function esc(value) {
    return String(value === null || value === undefined ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function naira(amount) {
    return '₦' + String(Math.round(Number(amount) || 0)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  }

  // Copy some text, for example an account number, so the customer can paste it into their bank app.
  function copyText(value) {
    function fallback() {
      var field = document.createElement('textarea');
      field.value = value;
      field.setAttribute('readonly', '');
      field.style.position = 'fixed';
      field.style.opacity = '0';
      document.body.appendChild(field);
      field.select();
      var copied = false;
      try { copied = document.execCommand('copy'); } catch (error) { copied = false; }
      document.body.removeChild(field);
      showToast(copied ? 'Copied' : 'Please copy it by hand: ' + value);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(value).then(function () { showToast('Copied'); }, fallback);
    } else {
      fallback();
    }
  }

  function firstName(name) {
    return String(name || '').split(' ')[0];
  }

  function formatDate(iso) {
    var date = new Date(iso);
    if (isNaN(date.getTime())) return '';
    return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' });
  }

  // A short message on the screen. Pass a button label and an action to add a button, for example Undo.
  function showToast(text, actionLabel, action) {
    var toast = $('#toast');
    toast.textContent = text;
    toast.classList.remove('has-action');
    if (actionLabel && action) {
      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'toast-action';
      button.textContent = actionLabel;
      button.addEventListener('click', function () {
        hideToast();
        action();
      });
      toast.appendChild(button);
      toast.classList.add('has-action');
    }
    toast.classList.add('show');
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      toast.classList.remove('show');
    }, action ? 8000 : 2800);
  }

  function hideToast() {
    window.clearTimeout(toastTimer);
    $('#toast').classList.remove('show');
  }

  // From anywhere on the site to the shop. On the shop page this only scrolls to the products.
  function goToShop(query) {
    if (isShopPage) {
      var shop = $('#shop');
      if (shop) shop.scrollIntoView({ behavior: 'smooth' });
      return;
    }
    window.location.href = '/shop/' + (query ? '?' + query : '');
  }

  function wholeNumber(value) {
    var number = parseInt(value, 10);
    return isNaN(number) || number < 0 ? 0 : number;
  }

  function setBusy(button, busy, label) {
    button.disabled = busy;
    button.textContent = label;
  }

  /* ---------- Talking to the Python API ---------- */

  function csrfToken() {
    try {
      var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]*)/);
      if (match) return decodeURIComponent(match[1]);
    } catch (error) {
      /* cookies are blocked in this frame */
    }
    return '';
  }

  // In a preview where the browser keeps no cookies, the server hands the page a session
  // key and the page sends it back on every call. When the server does not send one, the
  // page sends nothing and the normal cookie is used.
  // Returns the stored key, '' when there is none, and null when the browser blocks storage.
  function storedPreviewSession() {
    try {
      return window.localStorage.getItem(PREVIEW_SESSION_KEY) || '';
    } catch (error) {
      return null;
    }
  }

  // Another tab may have signed in or out since this page loaded. Follow the key that is
  // stored now, so a second tab never keeps sending a key the server has already replaced.
  function currentPreviewSession() {
    var stored = storedPreviewSession();
    if (stored !== null && stored !== state.previewSession) state.previewSession = stored;
    return state.previewSession;
  }

  function setPreviewSession(key) {
    state.previewSession = key;
    try {
      if (key) window.localStorage.setItem(PREVIEW_SESSION_KEY, key);
      else window.localStorage.removeItem(PREVIEW_SESSION_KEY);
    } catch (error) {
      /* storage is blocked: the session lasts until the page is closed */
    }
  }

  function api(path, options) {
    options = options || {};
    var method = options.method || 'GET';
    var headers = { Accept: 'application/json' };
    var body;
    if (options.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      body = JSON.stringify(options.body);
    }
    if (method !== 'GET') headers['X-CSRFToken'] = csrfToken();
    if (currentPreviewSession()) headers['X-Preview-Session'] = state.previewSession;

    function send() {
      return fetch('/api/' + path, { method: method, headers: headers, body: body, credentials: 'same-origin' });
    }

    // The first call brings back the session key, so a form waits for it.
    var ready = method === 'GET' ? Promise.resolve() : firstSessionCall;

    return ready.then(send).then(function (response) {
      var key = response.headers.get('X-Preview-Session');
      if (key) setPreviewSession(key);
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok) {
          var message = data.error || 'Something went wrong. Please try again.';
          if (response.status === 403 && method !== 'GET' && !csrfToken() && !state.previewSession) {
            // The browser is not keeping the security cookie, so no form can be sent.
            message = 'Your browser is not saving cookies for this preview, so the security check cannot pass. Open the shop in a new tab, or allow cookies for this site, then try again.';
          }
          var error = new Error(message);
          error.status = response.status;
          error.errors = data.errors || {};
          throw error;
        }
        return data;
      });
    }, function () {
      throw new Error('Cannot reach the shop server. Start it with: python manage.py runserver');
    });
  }

  /* ---------- Settings from the API ---------- */

  function applyConfig() {
    var cfg = state.config;
    $$('[data-config]').forEach(function (element) {
      var key = element.getAttribute('data-config');
      if (cfg[key]) element.textContent = cfg[key];
    });

    document.title = isShopPage ? 'Shop all perfumes | ' + cfg.name : cfg.name + ': ' + cfg.tagline + ' | ' + cfg.city;

    // The footer shows the WhatsApp number and the email once they are set in the admin.
    var html = '';
    if (cfg.whatsapp) {
      html += '<a href="https://wa.me/' + esc(cfg.whatsapp) + '" target="_blank" rel="noopener noreferrer">WhatsApp: +' + esc(cfg.whatsapp) + '</a>';
    }
    if (cfg.email) {
      html += (html ? '<br>' : '') + '<a href="mailto:' + esc(cfg.email) + '">' + esc(cfg.email) + '</a>';
    }
    $('#footerContact').innerHTML = html;
    $('#footerContact').hidden = !html;

    if (!state.zoneId && cfg.zones.length) state.zoneId = cfg.zones[0].id;
  }

  /* ---------- Products ---------- */

  function remember(product) {
    state.cache[product.slug] = product;
    return product;
  }

  function getProduct(slug) {
    if (state.cache[slug]) return Promise.resolve(state.cache[slug]);
    return api('products/' + encodeURIComponent(slug) + '/').then(function (data) {
      return remember(data.product);
    });
  }

  // The filters of the shop page, ready to be added to an address.
  function shopParams() {
    var params = [];
    if (state.category !== 'all') params.push('type=' + encodeURIComponent(state.category));
    state.brandFilter.forEach(function (brand) {
      params.push('brand=' + encodeURIComponent(brand));
    });
    if (state.query.trim()) params.push('q=' + encodeURIComponent(state.query.trim()));
    if (state.minPrice > 0) params.push('min_price=' + state.minPrice);
    if (state.maxPrice > 0) params.push('max_price=' + state.maxPrice);
    if (state.inStockOnly) params.push('in_stock=1');
    if (state.sort !== 'featured') params.push('sort=' + encodeURIComponent(state.sort));
    return params;
  }

  function hasFilters() {
    return shopParams().length > 0;
  }

  // Load the products that match the filters. Pass true to add the next page to the list on screen.
  function loadProducts(more) {
    var grid = $('#shopGrid');
    var requestId = ++productsRequest; // a slow, older reply must not replace a newer one
    var params = shopParams();
    params.push('limit=' + PAGE_SIZE);
    if (more) params.push('offset=' + state.products.length);
    if (!more) writeShopUrl();

    grid.classList.add('is-loading');
    return api('products/?' + params.join('&')).then(function (data) {
      if (requestId !== productsRequest) return;
      var list = data.products.map(remember);
      state.products = more ? state.products.concat(list) : list;
      state.matching = data.total;
      renderShop();
    }).catch(function (error) {
      if (requestId !== productsRequest) return;
      if (more) { // keep what is already on screen
        $('#loadMore').hidden = false;
        showToast(error.message);
        return;
      }
      state.products = [];
      state.matching = 0;
      $('#shopCount').textContent = error.message;
      showEmpty('We could not load the products', error.message, false);
    }).then(function () {
      if (requestId === productsRequest) grid.classList.remove('is-loading');
    });
  }

  // The whole range in brief: the brands and the types, and how many products each one has.
  function loadBrands() {
    return api('brands/').then(function (data) {
      state.brands = data.brands;
      state.types = data.types;
      state.totalProducts = data.total;
      if ($('#brandGrid')) renderBrands();
      renderShopFilters();
    });
  }

  function productCard(product) {
    var chip = product.in_stock
      ? '<span class="chip">In stock</span>'
      : '<span class="chip chip-soldout">Available to order</span>';
    var action = '<button class="btn btn-primary btn-sm" type="button" data-add="' + esc(product.slug) + '">Add to cart</button>';
    var lowStock = '';

    return (
      '<article class="card">' +
        '<button class="card-media" type="button" data-open="' + esc(product.slug) + '" aria-label="View ' + esc(product.name) + ' by ' + esc(product.brand) + '">' +
          '<img src="' + esc(product.image_url) + '" alt="' + esc(product.alt) + '" width="1024" height="1024" loading="lazy">' +
          chip +
        '</button>' +
        '<div class="card-body">' +
          '<p class="card-brand">' + esc(product.brand) + '</p>' +
          '<h3 class="card-title"><button type="button" data-open="' + esc(product.slug) + '">' + esc(product.name) + '</button></h3>' +
          '<p class="card-meta">' + esc(product.type_label) + ' · ' + esc(product.size) + '</p>' +
          '<p class="card-notes">' + esc(product.notes.top) + ' · ' + esc(product.notes.heart) + ' · ' + esc(product.notes.base) + '</p>' +
          lowStock +
          '<div class="card-foot">' +
            '<span class="price">' + naira(product.price) + '</span>' +
            action +
          '</div>' +
        '</div>' +
      '</article>'
    );
  }

  function showEmpty(title, text, showClear) {
    var empty = $('#shopEmpty');
    $('h3', empty).textContent = title;
    $('p', empty).textContent = text;
    $('[data-clear-filters]', empty).hidden = !showClear;
    empty.hidden = false;
    $('#shopGrid').hidden = true;
    $('#loadMore').hidden = true;
  }

  function renderShop() {
    var list = state.products;
    var shown = list.length;
    $('#shopGrid').innerHTML = list.map(productCard).join('');
    $('#shopCount').textContent = shown < state.matching
      ? 'Showing ' + shown + ' of ' + state.matching + ' perfumes'
      : state.matching + (state.matching === 1 ? ' perfume' : ' perfumes');
    $('#clearFilters').hidden = !hasFilters();
    $('#loadMore').hidden = shown >= state.matching;
    if (list.length) {
      $('#shopGrid').hidden = false;
      $('#shopEmpty').hidden = true;
    } else {
      showEmpty('Nothing matches those filters', 'Try a different word, or clear the filters to see the full range.', true);
    }
  }

  // The numbers beside the categories, and the brand list in the shop's filter panel.
  function renderShopFilters() {
    $$('[data-count-for]').forEach(function (element) {
      var code = element.getAttribute('data-count-for');
      var count = code === 'all' ? state.totalProducts : 0;
      state.types.forEach(function (type) {
        if (type.code === code) count = type.count;
      });
      var label = element.getAttribute('data-count-label');
      element.textContent = label ? count + ' ' + (count === 1 ? label.replace(/s$/, '') : label) : String(count);
    });

    var list = $('#brandFilters');
    if (!list) return;
    list.innerHTML = state.brands.map(function (brand) {
      var checked = state.brandFilter.indexOf(brand.name) > -1 ? ' checked' : '';
      return (
        '<li><label class="check">' +
          '<input type="checkbox" data-brand-filter="' + esc(brand.name) + '"' + checked + '>' +
          '<span>' + esc(brand.name) + '</span>' +
          '<span class="filter-count">' + brand.count + '</span>' +
        '</label></li>'
      );
    }).join('');
  }

  function syncCategoryPills() {
    $$('#categoryPills [data-category]').forEach(function (pill) {
      pill.setAttribute('aria-pressed', pill.getAttribute('data-category') === state.category ? 'true' : 'false');
    });
  }

  function syncPricePresets() {
    $$('[data-price]').forEach(function (button) {
      var range = button.getAttribute('data-price').split('-');
      var on = wholeNumber(range[0]) === state.minPrice && wholeNumber(range[1]) === state.maxPrice;
      button.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
  }

  // Show the current filters in the controls.
  function syncShopControls() {
    $('#searchInput').value = state.query;
    $('#sortSelect').value = state.sort;
    $('#minPrice').value = state.minPrice > 0 ? state.minPrice : '';
    $('#maxPrice').value = state.maxPrice > 0 ? state.maxPrice : '';
    $('#inStockOnly').checked = state.inStockOnly;
    $$('[data-brand-filter]').forEach(function (box) {
      box.checked = state.brandFilter.indexOf(box.getAttribute('data-brand-filter')) > -1;
    });
    syncCategoryPills();
    syncPricePresets();
  }

  // The shop page keeps its filters in the address, so a filtered view can be linked and bookmarked.
  function readShopUrl() {
    var params = new URLSearchParams(window.location.search);
    var type = params.get('type');
    state.category = TYPE_CODES.indexOf(type) > -1 ? type : 'all';
    state.brandFilter = params.getAll('brand').filter(function (brand) { return brand.trim() !== ''; });
    state.query = params.get('q') || '';
    var sort = params.get('sort');
    state.sort = ['price_asc', 'price_desc', 'name'].indexOf(sort) > -1 ? sort : 'featured';
    // The price is written as "min" and "max"; "min_price" and "max_price" are accepted too.
    state.minPrice = wholeNumber(params.get('min') || params.get('min_price'));
    state.maxPrice = wholeNumber(params.get('max') || params.get('max_price'));
    state.inStockOnly = params.get('in_stock') === '1';
  }

  function writeShopUrl() {
    // shopParams() uses the API's names for the price. The page's own address uses the short
    // names that readShopUrl() reads back, so a filtered view survives a reload or a bookmark.
    var params = shopParams().map(function (param) {
      if (param.indexOf('min_price=') === 0) return 'min=' + param.slice('min_price='.length);
      if (param.indexOf('max_price=') === 0) return 'max=' + param.slice('max_price='.length);
      return param;
    });
    window.history.replaceState(null, '', window.location.pathname + (params.length ? '?' + params.join('&') : ''));
  }

  function setCategory(category) {
    state.category = category;
    syncCategoryPills();
    loadProducts();
  }

  function clearFilters() {
    state.query = '';
    state.sort = 'featured';
    state.brandFilter = [];
    state.minPrice = 0;
    state.maxPrice = 0;
    state.inStockOnly = false;
    syncShopControls();
    setCategory('all');
  }

  function showBrand(brand) {
    state.query = '';
    state.brandFilter = [brand];
    syncShopControls();
    setCategory('all');
    goToShop();
  }

  /* ---------- Brand directory ---------- */

  function renderBrands() {
    var cards = state.brands.map(function (brand) {
      return (
        '<article class="brand-card">' +
          '<span class="label label-stock">In stock: ships from us</span>' +
          '<h3>' + esc(brand.name) + '</h3>' +
          '<p>' + brand.count + (brand.count === 1 ? ' product' : ' products') + ' in our range.</p>' +
          '<a class="link-btn" href="/shop/?brand=' + encodeURIComponent(brand.name) + '">See products</a>' +
        '</article>'
      );
    });

    // Two cards that explain what the labels above mean.
    cards.push(
      '<article class="brand-card">' +
        '<span class="label label-retailer">Official retailer in Nigeria</span>' +
        '<p>A shop the brand itself lists as authorized. We use this label only after checking the brand\'s store locator.</p>' +
      '</article>'
    );

    cards.push(
      '<article class="brand-card">' +
        '<span class="label label-brand">Official brand store</span>' +
        '<p>The brand\'s own website. We check whether it ships to Nigeria and say so on the listing.</p>' +
      '</article>'
    );

    $('#brandGrid').innerHTML = cards.join('');
  }

  /* ---------- Guides ---------- */

  function renderGuides() {
    $('#guidesGrid').innerHTML = (content.guides || []).map(function (guide) {
      return (
        '<article class="guide-card">' +
          '<p class="eyebrow">' + esc(guide.tag) + '</p>' +
          '<h3>' + esc(guide.title) + '</h3>' +
          '<p>' + esc(guide.summary) + '</p>' +
          '<button class="link-btn" type="button" data-guide="' + esc(guide.id) + '">Read guide</button>' +
        '</article>'
      );
    }).join('');
  }

  /* ---------- Dialogs ---------- */

  function focusable(root) {
    return $$('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])', root)
      .filter(function (element) { return element.getClientRects().length > 0; });
  }

  function openDialog(overlay, focusElement, onClose) {
    hideToast(); // a dialog covers the page, so a message about the page would only get in the way
    if (activeDialog && activeDialog !== overlay) {
      afterClose = null; // the dialog underneath is being replaced, not closed
      closeDialog(activeDialog, true);
    }
    if (!activeDialog) lastFocused = document.activeElement;

    overlay.hidden = false;
    document.body.classList.add('no-scroll');
    activeDialog = overlay;
    afterClose = onClose || null;

    window.requestAnimationFrame(function () {
      overlay.classList.add('is-open');
      var target = focusElement || $('[data-close]', overlay);
      if (target && !target.disabled) target.focus();
    });
  }

  function closeDialog(overlay, keepScroll) {
    if (!overlay) return;
    // Closing the sign-in dialog means the customer gave up on ordering for now, so a later
    // sign-in (from the account button, say) must not open checkout by itself.
    if (overlay === $('#authModal')) state.checkoutAfterAuth = false;
    overlay.classList.remove('is-open');
    window.setTimeout(function () {
      if (activeDialog !== overlay) overlay.hidden = true;
    }, 200);
    if (activeDialog === overlay) activeDialog = null;
    if (!keepScroll) document.body.classList.remove('no-scroll');
    if (lastFocused && typeof lastFocused.focus === 'function') {
      lastFocused.focus();
      lastFocused = null;
    }

    var callback = afterClose;
    afterClose = null;
    if (callback && !keepScroll) {
      // Let this dialog fade out first, then show what the customer came from.
      window.setTimeout(function () {
        if (!activeDialog) callback();
      }, 200);
    }
  }

  document.addEventListener('keydown', function (event) {
    if (!activeDialog) return;

    if (event.key === 'Escape') {
      event.preventDefault();
      closeDialog(activeDialog);
      return;
    }

    if (event.key === 'Tab') {
      var items = focusable(activeDialog);
      if (!items.length) return;
      var first = items[0];
      var last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
  });

  $$('.overlay').forEach(function (overlay) {
    overlay.addEventListener('click', function (event) {
      if (event.target === overlay) closeDialog(overlay);
    });
  });

  /* ---------- Reader: guides and policies ---------- */

  function openReader(tag, title, note, paragraphs) {
    $('#readerTag').textContent = tag || '';
    $('#readerTitle').textContent = title;
    var noteElement = $('#readerNote');
    if (note) {
      noteElement.textContent = note;
      noteElement.hidden = false;
    } else {
      noteElement.hidden = true;
    }
    $('#readerBody').innerHTML = (paragraphs || []).map(function (paragraph) {
      return '<p>' + esc(paragraph) + '</p>';
    }).join('');
    openDialog($('#readerModal'));
  }

  function openGuide(id) {
    var guide = (content.guides || []).filter(function (item) { return item.id === id; })[0];
    if (guide) openReader(guide.tag, guide.title, '', guide.body);
  }

  function openPolicy(id) {
    var policy = (content.policies || {})[id];
    if (policy) openReader('Policy', policy.title, policy.note, policy.body);
  }

  /* ---------- Product dialog ---------- */

  function renderProduct(product) {
    state.currentProduct = product;
    $('#pmImage').src = product.image_url;
    $('#pmImage').alt = product.alt;
    $('#pmBrand').textContent = product.brand;
    $('#pmTitle').textContent = product.name;
    $('#pmMeta').textContent = product.type_label + ' · ' + product.size;
    $('#pmPrice').textContent = naira(product.price);
    $('#pmSummary').textContent = product.summary;
    $('#pmTop').textContent = product.notes.top;
    $('#pmHeart').textContent = product.notes.heart;
    $('#pmBase').textContent = product.notes.base;
    $('#pmLabel').textContent = product.label;
    $('#pmSupplier').textContent = product.supplier;
    $('#pmNafdac').textContent = product.nafdac || 'Added per product before launch';
    $('#pmDelivery').textContent = product.alcohol
      ? 'Contains alcohol: delivered by road rider in ' + state.config.city + ', or by courier where the courier has accepted it in writing.'
      : 'Alcohol-free: ships as an ordinary parcel to any city.';
  }

  function openProduct(slug) {
    var cached = state.cache[slug];
    if (cached) {
      renderProduct(cached);
      openDialog($('#productModal'));
    }
    // A product opened from a card is already in the cache, so getProduct() answers at once
    // and the dialog shows the same copy as the card. Only a product that is not cached yet
    // is fetched, and then the dialog opens when it arrives. The server prices the cart and
    // the order, so a price that changed after the page loaded is never charged.
    getProduct(slug).then(function (product) {
      renderProduct(product);
      if (!cached && !activeDialog) openDialog($('#productModal'));
    }).catch(function (error) {
      showToast(error.message);
    });
  }

  $('#pmAdd').addEventListener('click', function () {
    if (state.currentProduct) addToBag(state.currentProduct.slug, 1).catch(reportError);
  });

  $('#pmAsk').addEventListener('click', function () {
    var product = state.currentProduct;
    if (!product) return;
    openComposer(
      'Ask about ' + product.name,
      'Hello ' + state.config.name + ', I have a question about ' + product.name + ' (' + product.brand + ', ' + product.size + '): '
    );
  });

  /* ---------- Cart ---------- */

  function guestBag() {
    try {
      var parsed = JSON.parse(window.localStorage.getItem(GUEST_BAG_KEY) || '[]');
      if (!Array.isArray(parsed)) return [];
      var quantities = {};
      parsed.forEach(function (entry) {
        if (!entry || typeof entry.slug !== 'string' || !entry.slug) return;
        var quantity = Number(entry.quantity);
        if (!isFinite(quantity) || Math.floor(quantity) !== quantity || quantity < 1) return;
        quantities[entry.slug] = Math.min(MAX_ITEM_QUANTITY, (quantities[entry.slug] || 0) + quantity);
      });
      return Object.keys(quantities).map(function (slug) {
        return { slug: slug, quantity: quantities[slug] };
      });
    } catch (error) {
      return [];
    }
  }

  function saveGuestBag(entries) {
    try {
      window.localStorage.setItem(GUEST_BAG_KEY, JSON.stringify(entries));
    } catch (error) {
      /* Private browsing or a framed preview: the cart still works until the page is closed. */
    }
  }

  function guestBagEntries() {
    return state.cart.map(function (item) {
      return { slug: item.slug, quantity: item.quantity };
    });
  }

  function findCartItem(slug) {
    return state.cart.filter(function (item) { return item.slug === slug; })[0] || null;
  }

  function cartCount() {
    return state.cart.reduce(function (total, item) { return total + item.quantity; }, 0);
  }

  function cartSubtotal() {
    return state.cart.reduce(function (total, item) { return total + item.price * item.quantity; }, 0);
  }

  function setCart(cart) {
    var items = (cart && cart.items) || [];
    // Keep the number the customer just chose for a product whose request is still on its way.
    Object.keys(quantityQueue).forEach(function (slug) {
      var wanted = quantityQueue[slug].quantity;
      if (wanted < 1) {
        items = items.filter(function (entry) { return entry.slug !== slug; });
        return;
      }
      var item = items.filter(function (entry) { return entry.slug === slug; })[0];
      if (item) {
        item.quantity = wanted;
        item.line_total = item.price * wanted;
      }
    });
    state.cart = items;
    saveGuestBag(state.user ? [] : guestBagEntries());
    refreshCartUi();
  }

  // A visitor who is not signed in keeps the cart in this browser.
  function buildGuestCart() {
    var entries = guestBag();
    if (!entries.length) {
      state.cart = [];
      return Promise.resolve();
    }
    return Promise.all(entries.map(function (entry) {
      return getProduct(entry.slug).then(function (product) {
        return { product: product, quantity: entry.quantity };
      }, function () {
        return null; // the product no longer exists
      });
    })).then(function (results) {
      state.cart = results.filter(Boolean).map(function (result) {
        var product = result.product;
        return {
          slug: product.slug,
          name: product.name,
          brand: product.brand,
          size: product.size,
          price: product.price,
          image_url: product.image_url,
          quantity: result.quantity,
          line_total: product.price * result.quantity,
          in_stock: product.in_stock
        };
      });
      saveGuestBag(guestBagEntries());
    });
  }

  function addToBag(slug, quantity) {
    quantity = quantity || 1;
    if (state.user) {
      return api('cart/items/', { method: 'POST', body: { slug: slug, quantity: quantity } }).then(function (data) {
        setCart(data.cart);
        showToast((findCartItem(slug) || {}).name + ' added to your cart');
      });
    }

    return getProduct(slug).then(function (product) {
      var item = findCartItem(slug);
      var next = Math.min(MAX_ITEM_QUANTITY, (item ? item.quantity : 0) + quantity);
      if (item) {
        item.quantity = next;
        item.line_total = item.price * next;
      } else {
        state.cart.push({
          slug: product.slug,
          name: product.name,
          brand: product.brand,
          size: product.size,
          price: product.price,
          image_url: product.image_url,
          quantity: next,
          line_total: product.price * next,
          in_stock: product.in_stock
        });
      }
      saveGuestBag(guestBagEntries());
      refreshCartUi();
      showToast(product.name + ' added to your cart');
    });
  }

  // Change the number on the screen at once, then tell the server. There is no limit on the
  // number: only one request per product is on its way at a time, and the newest number wins.
  function changeQuantity(slug, next) {
    next = Math.max(0, Math.floor(Number(next) || 0));
    var item = findCartItem(slug);
    if (!item) return Promise.resolve();

    if (!state.user && next > MAX_ITEM_QUANTITY) {
      next = MAX_ITEM_QUANTITY;
      showToast('The most one order can hold of one product is ' + MAX_ITEM_QUANTITY + '.');
    }

    if (next < 1) {
      state.cart = state.cart.filter(function (entry) { return entry.slug !== slug; });
    } else {
      item.quantity = next;
      item.line_total = item.price * next;
    }
    if (!state.user) saveGuestBag(guestBagEntries());
    refreshCartUi();

    if (!state.user) return Promise.resolve(); // a visitor's cart lives in this browser only

    var job = quantityQueue[slug] || (quantityQueue[slug] = { quantity: next, sent: null, sending: false, promise: null });
    job.quantity = next;
    if (job.sending) return job.promise;

    job.sending = true;
    job.promise = (function send() {
      var wanted = job.quantity;
      job.sent = wanted;
      var request = wanted < 1
        ? api('cart/items/' + encodeURIComponent(slug) + '/', { method: 'DELETE' })
        : api('cart/items/' + encodeURIComponent(slug) + '/', { method: 'PATCH', body: { quantity: wanted } });
      return request.then(function (data) {
        if (job.quantity !== wanted) return send(); // a newer number came while this one was on its way
        delete quantityQueue[slug];
        var serverItem = (data.cart.items || []).filter(function (entry) { return entry.slug === slug; })[0];
        if (wanted > 0 && serverItem && serverItem.quantity < wanted) {
          showToast('The most one order can hold of one product is ' + serverItem.quantity + '.');
        }
        setCart(data.cart);
      }, function (error) {
        if (job.quantity !== wanted) return send(); // a newer number is waiting: try that one, not nothing
        delete quantityQueue[slug];
        // Nothing newer is waiting. Show the cart as the server has it.
        return api('cart/').then(function (data) {
          setCart(data.cart);
          throw error;
        });
      });
    })();
    return job.promise;
  }

  // Closing or reloading the page must not lose a number that is still waiting for its turn.
  // Such a request is allowed to outlive the page.
  window.addEventListener('pagehide', function () {
    Object.keys(quantityQueue).forEach(function (slug) {
      var job = quantityQueue[slug];
      if (!job || job.quantity === job.sent) return; // the newest number is already on its way
      var wanted = job.quantity;
      var headers = { Accept: 'application/json' };
      var body;
      if (wanted > 0) {
        headers['Content-Type'] = 'application/json';
        body = JSON.stringify({ quantity: wanted });
      }
      headers['X-CSRFToken'] = csrfToken();
      if (currentPreviewSession()) headers['X-Preview-Session'] = state.previewSession;
      fetch('/api/cart/items/' + encodeURIComponent(slug) + '/', {
        method: wanted < 1 ? 'DELETE' : 'PATCH',
        headers: headers,
        body: body,
        credentials: 'same-origin',
        keepalive: true
      }).catch(function () { /* the page is going away */ });
    });
  });

  function reportError(error) {
    showToast(error.message || 'Something went wrong.');
  }

  function updateBagCount() {
    var count = cartCount();
    var badge = $('#bagCount');
    badge.textContent = count;
    badge.hidden = count === 0;
    $('#bagBtn').setAttribute('aria-label', 'Open cart' + (count ? ', ' + count + (count === 1 ? ' item' : ' items') : ''));
  }

  function refreshCartUi() {
    updateBagCount();
    if (activeDialog === $('#bagDrawer')) renderBag();
  }

  function bagItemsHtml() {
    return state.cart.map(function (item) {
      return (
        '<div class="bag-item">' +
          '<img src="' + esc(item.image_url) + '" alt="" width="64" height="80">' +
          '<div>' +
            '<h3>' + esc(item.name) + '</h3>' +
            '<p>' + esc(item.brand) + ' · ' + esc(item.size) + '</p>' +
            '<div class="bag-item-controls">' +
              '<div class="qty" role="group" aria-label="Quantity for ' + esc(item.name) + '">' +
                '<button type="button" data-dec="' + esc(item.slug) + '" aria-label="Decrease quantity of ' + esc(item.name) + '">−</button>' +
                '<input type="number" min="1" step="1" inputmode="numeric" value="' + item.quantity + '" data-qty="' + esc(item.slug) + '" aria-label="Quantity of ' + esc(item.name) + '">' +
                '<button type="button" data-inc="' + esc(item.slug) + '" aria-label="Increase quantity of ' + esc(item.name) + '">+</button>' +
              '</div>' +
              '<button class="remove-btn" type="button" data-remove="' + esc(item.slug) + '">Remove</button>' +
            '</div>' +
          '</div>' +
          '<div class="line-price">' + naira(item.line_total) + '</div>' +
        '</div>'
      );
    }).join('');
  }

  function bagSummaryHtml() {
    return (
      '<div><span>Subtotal</span><span>' + naira(cartSubtotal()) + '</span></div>' +
      '<div class="muted"><span>Delivery</span><span>Added at checkout</span></div>'
    );
  }

  function renderBag() {
    var body = $('#bagBody');
    var foot = $('#bagFoot');

    // Remember which control has the keyboard focus, so drawing the cart again does not lose it.
    var focused = document.activeElement;
    var focusKey = focused && body.contains(focused)
      ? ['qty', 'inc', 'dec', 'remove'].filter(function (key) { return focused.hasAttribute('data-' + key); })[0]
      : null;
    var focusSlug = focusKey ? focused.getAttribute('data-' + focusKey) : null;

    if (!state.cart.length) {
      body.innerHTML =
        '<div class="bag-empty">' +
          '<h3>Your cart is empty</h3>' +
          '<p>Add a scent to start your order.</p>' +
          '<button class="btn btn-primary" type="button" id="bagBrowse">Browse perfumes</button>' +
        '</div>';
      foot.innerHTML = '';
      return;
    }

    var amount = cartSubtotal();
    var threshold = Number(state.config.free_delivery_threshold) || 0;
    // While the cart is below the free-delivery amount, show how much is left. Nothing is
    // shown once it is reached; the summary says the delivery is free.
    var progress = '';
    if (threshold > 0 && amount < threshold) {
      var remaining = threshold - amount;
      var percent = Math.min(100, Math.round((amount / threshold) * 100));
      progress =
        '<div class="progress">' +
          'Add ' + naira(remaining) + ' more for free delivery.' +
          '<div class="progress-bar" aria-hidden="true"><span style="width:' + percent + '%"></span></div>' +
        '</div>';
    }

    body.innerHTML = '<div class="bag-items" id="bagItems">' + bagItemsHtml() + '</div>' + progress;
    foot.innerHTML =
      '<div class="summary" id="bagSummary">' + bagSummaryHtml() + '</div>' +
      '<button class="btn btn-primary btn-block" type="button" id="bagCheckout">' + (state.user ? 'Proceed to checkout' : 'Sign in to order') + '</button>' +
      '<p class="bag-note">' + (state.user
        ? 'No payment is taken on this site. You pay on delivery or by bank transfer.'
        : 'Your cart is saved on this device. Sign in to keep it everywhere and to place an order.') + '</p>';

    if (focusKey) {
      var again = $('[data-' + focusKey + '="' + focusSlug + '"]', body) || $('[data-close]', $('#bagDrawer'));
      if (again) again.focus();
    }
  }

  // A number typed into a quantity box is applied when the customer leaves the box or presses Enter.
  $('#bagBody').addEventListener('change', function (event) {
    var input = event.target.closest('[data-qty]');
    if (!input) return;
    var item = findCartItem(input.getAttribute('data-qty'));
    if (!item) return;
    var next = Math.floor(Number(input.value));
    if (!isFinite(next) || next < 1) {
      input.value = item.quantity; // an empty or zero box goes back to the number it had
      return;
    }
    changeQuantity(item.slug, next).catch(reportError);
  });

  $('#bagBtn').addEventListener('click', function () {
    renderBag();
    openDialog($('#bagDrawer'));
  });

  /* ---------- Forms: errors ---------- */

  function setFieldError(input, message) {
    if (!input) return;
    input.setAttribute('aria-invalid', 'true');
    var error = document.getElementById(input.id + 'Error');
    if (error) error.textContent = message;
  }

  function clearErrors(root) {
    $$('[aria-invalid]', root).forEach(function (element) { element.removeAttribute('aria-invalid'); });
    $$('.field-error, .form-error', root).forEach(function (element) { element.textContent = ''; });
  }

  function requireFields(fields) {
    var first = null;
    fields.forEach(function (field) {
      var input = document.getElementById(field[0]);
      if (!input.value.trim()) {
        setFieldError(input, field[1]);
        if (!first) first = input;
      }
    });
    if (first) first.focus();
    return !first;
  }

  // Show the errors the server sent, for example {"email": ["Enter a valid email address."]}
  function showServerErrors(errors, fieldMap) {
    var shown = false;
    Object.keys(errors || {}).forEach(function (key) {
      var input = document.getElementById(fieldMap[key]);
      var message = (errors[key] || [])[0];
      if (input && message) {
        setFieldError(input, message);
        shown = true;
      }
    });
    return shown;
  }

  function setFormError(element, message) {
    if (element) element.textContent = message;
  }

  /* ---------- Account ---------- */

  function updateAccountUi() {
    var button = $('#accountBtn');
    if (state.user) {
      $('#accountLabel').textContent = firstName(state.user.name);
      button.setAttribute('aria-label', 'Your account, ' + state.user.name);
    } else {
      $('#accountLabel').textContent = 'Sign in';
      button.setAttribute('aria-label', 'Sign in or create an account');
    }
  }

  function switchAuth(mode) {
    var login = mode !== 'register';
    $('#showLogin').setAttribute('aria-pressed', login ? 'true' : 'false');
    $('#showRegister').setAttribute('aria-pressed', login ? 'false' : 'true');
    $('#loginForm').hidden = !login;
    $('#registerForm').hidden = login;
  }

  function openAuth(mode, hint) {
    switchAuth(mode || 'login');
    $('#authHint').textContent = hint || 'Sign in or create an account to save your cart and place an order.';
    clearErrors($('#authModal'));
    openDialog($('#authModal'), mode === 'register' ? $('#regName') : $('#loginEmail'));
  }

  function submitAuth(event, mode) {
    event.preventDefault();
    var register = mode === 'register';
    var form = register ? $('#registerForm') : $('#loginForm');
    var generalError = $(register ? '#registerError' : '#loginError');
    clearErrors($('#authModal'));

    var body;
    if (register) {
      if (!requireFields([
        ['regName', 'Please enter your name.'],
        ['regEmail', 'Please enter your email.'],
        ['regPassword', 'Choose a password.']
      ])) return;
      body = {
        name: $('#regName').value.trim(),
        email: $('#regEmail').value.trim(),
        phone: $('#regPhone').value.trim(),
        password: $('#regPassword').value
      };
    } else {
      if (!requireFields([
        ['loginEmail', 'Please enter your email.'],
        ['loginPassword', 'Please enter your password.']
      ])) return;
      body = { email: $('#loginEmail').value.trim(), password: $('#loginPassword').value };
    }
    body.items = guestBagEntries(); // bring over the cart saved in this browser

    var button = $('button[type="submit"]', form);
    var label = button.textContent;
    setBusy(button, true, register ? 'Creating your account…' : 'Signing in…');

    api(register ? 'auth/register/' : 'auth/login/', { method: 'POST', body: body })
      .then(function (data) {
        state.user = data.user;
        setCart(data.cart);
        updateAccountUi();
        form.reset();
        showToast((register ? 'Account created. Welcome, ' : 'Signed in as ') + firstName(data.user.name));
        var goToCheckout = state.checkoutAfterAuth;
        state.checkoutAfterAuth = false;
        if (activeDialog) closeDialog(activeDialog, true);
        return loadProfile().then(function () {
          if (goToCheckout) openCheckout();
        });
      })
      .catch(function (error) {
        var shown = showServerErrors(error.errors, {
          name: 'regName',
          email: register ? 'regEmail' : 'loginEmail',
          phone: 'regPhone',
          password: register ? 'regPassword' : 'loginPassword'
        });
        setFormError(generalError, shown ? 'Please fix the errors above.' : error.message);
      })
      .then(function () {
        setBusy(button, false, label);
      });
  }

  $('#loginForm').addEventListener('submit', function (event) { submitAuth(event, 'login'); });
  $('#registerForm').addEventListener('submit', function (event) { submitAuth(event, 'register'); });
  $('#showLogin').addEventListener('click', function () { switchAuth('login'); $('#loginEmail').focus(); });
  $('#showRegister').addEventListener('click', function () { switchAuth('register'); $('#regName').focus(); });

  function signOut() {
    api('auth/logout/', { method: 'POST' }).then(function () {
      state.user = null;
      state.addresses = [];
      state.profileTab = 'orders';
      setCart({ items: [] });
      updateAccountUi();
      if (activeDialog) closeDialog(activeDialog);
      showToast('You are signed out');
    }).catch(reportError);
  }

  $('#signOutBtn').addEventListener('click', signOut);

  function openAccount() {
    if (!state.user) {
      openAuth('login');
      return;
    }
    renderAccountHeader();
    detailsEdited = false;
    fillDetailsForm();
    clearSaved($('#detailsForm button[type="submit"]'), 'Save details');
    clearSaved($('#passwordForm button[type="submit"]'), 'Change password');
    renderAddresses();
    fillZoneSelect($('#addressZone'), state.zoneId);
    closeAddressForm();
    showProfileTab(state.profileTab);
    $('#ordersList').innerHTML = '<p class="orders-empty">Loading your orders…</p>';
    openDialog($('#accountModal'), $('.tab[aria-selected="true"]', $('#accountModal')));
    loadOrders();
    loadProfile();
  }

  function loadOrders() {
    return api('orders/').then(function (data) {
      var list = $('#ordersList');
      if (!data.orders.length) {
        list.innerHTML = '<p class="orders-empty">You have not placed an order yet.</p>';
        return;
      }
      list.innerHTML = data.orders.map(function (order) {
        var count = order.items.length;
        return (
          '<button class="order-row" type="button" data-order="' + esc(order.order_number) + '">' +
            '<strong>' + esc(order.order_number) + '</strong>' +
            '<span class="status status-' + esc(order.status) + '">' + esc(order.status_label) + '</span>' +
            '<span>' + esc(formatDate(order.created_at)) + ' · ' + count + (count === 1 ? ' item' : ' items') + '</span>' +
            '<span class="order-total">' + naira(order.total) + (order.delivery.fee === null ? ' + delivery' : '') + '</span>' +
          '</button>'
        );
      }).join('');
    }).catch(function (error) {
      $('#ordersList').textContent = error.message;
    });
  }

  /* ---------- Profile: details, saved addresses, password ---------- */

  // The account dialog has one tab per section.
  function showProfileTab(name) {
    state.profileTab = name;
    $$('.tab', $('#accountModal')).forEach(function (tab) {
      tab.setAttribute('aria-selected', tab.getAttribute('data-tab') === name ? 'true' : 'false');
    });
    $$('.tab-panel', $('#accountModal')).forEach(function (panel) {
      panel.hidden = panel.getAttribute('data-panel') !== name;
    });
  }

  $$('.tab', $('#accountModal')).forEach(function (tab) {
    tab.addEventListener('click', function () { showProfileTab(this.getAttribute('data-tab')); });
  });

  function renderAccountHeader() {
    var name = state.user.name || '';
    $('#accountTitle').textContent = 'Hello, ' + firstName(name);
    $('#accountDetails').textContent = state.user.email;
    $('#accountAvatar').textContent = (name.trim().charAt(0) || 'S').toUpperCase();
  }

  // The profile was changed on this page. A reply that was already on its way is older than
  // the change, so it must not be allowed to put back what the customer has just replaced.
  function profileChanged() {
    profileRequest += 1;
  }

  // Ask the server for everything the profile shows.
  function loadProfile() {
    var requestId = ++profileRequest;
    return api('profile/').then(function (data) {
      if (requestId !== profileRequest) return;
      state.user = data.user;
      state.addresses = data.addresses;
      updateAccountUi();
      renderAccountHeader();
      fillDetailsForm();
      renderAddresses();
      fillZoneSelect($('#addressZone'), state.zoneId);
    }).catch(function (error) {
      if (requestId !== profileRequest) return;
      showToast(error.message || 'Your profile could not be loaded.');
    });
  }

  // --- Details ---

  function fillDetailsForm() {
    // Never wipe what the customer is typing: the profile may still be on its way.
    if (!detailsEdited) $('#profileName').value = state.user.name || '';
    $('#profileEmail').value = state.user.email || '';
  }

  // After a form is saved, its button stops being dark green and says so with a tick.
  function markSaved(button, text) {
    button.disabled = false;
    button.classList.add('is-saved');
    button.innerHTML =
      '<svg class="check-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>' +
      '<span>' + esc(text) + '</span>';
  }

  // Typing again means there is something new to save, so the button goes back to normal.
  function clearSaved(button, label) {
    button.disabled = false;
    button.classList.remove('is-saved');
    button.textContent = label;
  }

  $('#detailsForm').addEventListener('submit', function (event) {
    event.preventDefault();
    var form = this;
    var button = $('button[type="submit"]', form);
    clearErrors(form);
    if (!requireFields([['profileName', 'Please enter your name.']])) return;

    var wanted = $('#profileName').value.trim().replace(/\s+/g, ' ');
    clearSaved(button, 'Save details');
    setBusy(button, true, 'Saving…');
    profileChanged();

    api('profile/details/', { method: 'PATCH', body: { name: $('#profileName').value.trim() } })
      .then(function (data) {
        state.user = data.user;
        detailsEdited = false;
        updateAccountUi();
        renderAccountHeader();
        $('#profileName').value = data.user.name || '';
        var saved = String(data.user.name || '').trim().replace(/\s+/g, ' ');
        if (saved !== wanted) {
          // The server kept something else. Say so instead of pretending it was saved.
          setFormError($('#detailsError'), 'The name could not be saved as you typed it. It is now "' + data.user.name + '".');
          setBusy(button, false, 'Save details');
          return;
        }
        markSaved(button, 'Saved');
      })
      .catch(function (error) {
        var shown = showServerErrors(error.errors, { name: 'profileName' });
        setFormError($('#detailsError'), shown ? 'Please fix the errors above.' : error.message);
        setBusy(button, false, 'Save details');
      });
  });

  $('#detailsForm').addEventListener('input', function () {
    detailsEdited = true;
    clearSaved($('button[type="submit"]', this), 'Save details');
  });

  // --- Saved addresses ---

  function fillZoneSelect(select, chosen) {
    select.innerHTML = (state.config.zones || []).map(function (zone) {
      return '<option value="' + esc(zone.id) + '"' + (String(zone.id) === String(chosen) ? ' selected' : '') + '>' + esc(zone.label) + '</option>';
    }).join('');
  }

  function renderAddresses() {
    var list = $('#addressList');
    if (!state.addresses.length) {
      list.innerHTML = '<p class="orders-empty">You have not saved an address yet. Add one and checkout will fill itself in.</p>';
    } else {
      list.innerHTML = state.addresses.map(function (address) {
        return (
          '<article class="saved-card">' +
            '<h4>' + esc(address.label) + (address.is_default ? ' <span class="badge">Default</span>' : '') + '</h4>' +
            '<p>' + esc(address.recipient_name) + ' · ' + esc(address.phone) + '</p>' +
            '<p>' + esc(address.street) + ', ' + esc(address.zone) + '</p>' +
            (address.note ? '<p>' + esc(address.note) + '</p>' : '') +
            '<div class="saved-actions">' +
              (address.is_default ? '' : '<button class="link-btn" type="button" data-address-default="' + esc(address.id) + '">Use at checkout</button>') +
              '<button class="link-btn" type="button" data-address-edit="' + esc(address.id) + '">Edit</button>' +
              '<button class="link-btn" type="button" data-address-delete="' + esc(address.id) + '">Delete</button>' +
            '</div>' +
          '</article>'
        );
      }).join('');
    }
    var addButton = $('#addAddressBtn');
    var full = state.addresses.length >= 10;
    addButton.hidden = full;
    // Say which it is every time: the label was changed to the "full" one once and never put back.
    addButton.textContent = full ? 'You can save up to 10 addresses' : 'Add an address';
  }

  function openAddressForm(address) {
    var form = $('#addressForm');
    clearErrors(form);
    $('#addressId').value = address ? address.id : '';
    $('#addressFormTitle').textContent = address ? 'Edit address' : 'New address';
    $('#addressLabel').value = address ? address.label : 'Home';
    $('#addressName').value = address ? address.recipient_name : (state.user.name || '');
    $('#addressPhone').value = address ? address.phone : (state.user.phone || '');
    $('#addressStreet').value = address ? address.street : '';
    fillZoneSelect($('#addressZone'), address ? address.zone_id : state.zoneId);
    $('#addressNote').value = address ? address.note : '';
    // The address used at checkout is changed with "Use at checkout", not here.
    $('#addressDefaultRow').hidden = Boolean(address);
    $('#addressDefault').checked = false;
    form.hidden = false;
    $('#addAddressBtn').hidden = true;
    $('#addressName').focus();
  }

  function closeAddressForm() {
    $('#addressForm').hidden = true;
    renderAddresses(); // puts the "Add an address" button back in the right state
  }

  // The first click on Delete only arms the button. A second click within five seconds deletes.
  function armDelete(button) {
    button.setAttribute('data-armed', 'yes');
    button.textContent = 'Click again to delete';
    window.setTimeout(function () {
      if (!button.isConnected) return;
      button.removeAttribute('data-armed');
      button.textContent = 'Delete';
    }, 5000);
  }

  // Put back an address that was deleted by mistake.
  function restoreAddress(address) {
    if (!address || findAddress(address.id)) return;
    profileChanged();
    api('profile/addresses/', {
      method: 'POST',
      body: {
        label: address.label,
        recipient_name: address.recipient_name,
        phone: address.phone,
        street: address.street,
        zone_id: address.zone_id,
        note: address.note,
        is_default: address.is_default
      }
    }).then(function (data) {
      state.addresses = data.addresses;
      renderAddresses();
      showToast('Address restored');
    }).catch(reportError);
  }

  $('#addAddressBtn').addEventListener('click', function () { openAddressForm(null); });
  $('#cancelAddressBtn').addEventListener('click', closeAddressForm);

  function findAddress(id) {
    for (var i = 0; i < state.addresses.length; i += 1) {
      if (String(state.addresses[i].id) === String(id)) return state.addresses[i];
    }
    return null;
  }

  $('#addressForm').addEventListener('submit', function (event) {
    event.preventDefault();
    var form = this;
    clearErrors(form);
    if (!requireFields([
      ['addressName', 'Enter the name of the person who will receive the order.'],
      ['addressPhone', 'Enter a phone number.'],
      ['addressStreet', 'Enter the street address.']
    ])) return;

    var id = $('#addressId').value;
    var body = {
      label: $('#addressLabel').value,
      recipient_name: $('#addressName').value.trim(),
      phone: $('#addressPhone').value.trim(),
      street: $('#addressStreet').value.trim(),
      zone_id: Number($('#addressZone').value),
      note: $('#addressNote').value.trim()
    };
    if (!id) body.is_default = $('#addressDefault').checked;

    var button = $('button[type="submit"]', form);
    var label = button.textContent;
    setBusy(button, true, 'Saving…');
    profileChanged();

    api(id ? 'profile/addresses/' + id + '/' : 'profile/addresses/', { method: id ? 'PATCH' : 'POST', body: body })
      .then(function (data) {
        state.addresses = data.addresses;
        closeAddressForm();
        showToast(id ? 'Address updated' : 'Address saved');
      })
      .catch(function (error) {
        var shown = showServerErrors(error.errors, {
          label: 'addressLabel',
          recipient_name: 'addressName',
          phone: 'addressPhone',
          street: 'addressStreet',
          zone_id: 'addressZone',
          note: 'addressNote'
        });
        setFormError($('#addressError'), shown ? 'Please fix the errors above.' : error.message);
      })
      .then(function () { setBusy(button, false, label); });
  });

  $('#addressList').addEventListener('click', function (event) {
    var target = event.target.closest('[data-address-default], [data-address-edit], [data-address-delete]');
    if (!target) return;
    var id = target.getAttribute('data-address-default') || target.getAttribute('data-address-edit') || target.getAttribute('data-address-delete');
    if (target.hasAttribute('data-address-edit')) {
      openAddressForm(findAddress(id));
    } else if (target.hasAttribute('data-address-default')) {
      profileChanged();
      api('profile/addresses/' + id + '/default/', { method: 'POST' }).then(function (data) {
        state.addresses = data.addresses;
        renderAddresses();
        showToast('This address will be used at checkout');
      }).catch(reportError);
    } else if (!target.hasAttribute('data-armed')) {
      armDelete(target);
    } else {
      var removed = findAddress(id);
      profileChanged();
      api('profile/addresses/' + id + '/delete/', { method: 'DELETE' }).then(function (data) {
        state.addresses = data.addresses;
        closeAddressForm();
        showToast('Address deleted', 'Undo', function () { restoreAddress(removed); });
      }).catch(reportError);
    }
  });

  // --- Password ---

  $('#passwordForm').addEventListener('submit', function (event) {
    event.preventDefault();
    var form = this;
    clearErrors(form);
    if (!requireFields([
      ['currentPassword', 'Enter the password you use now.'],
      ['newPassword', 'Enter a new password.'],
      ['confirmPassword', 'Repeat the new password.']
    ])) return;
    if ($('#newPassword').value !== $('#confirmPassword').value) {
      setFieldError($('#confirmPassword'), 'The two new passwords do not match.');
      $('#confirmPassword').focus();
      return;
    }

    var button = $('button[type="submit"]', form);
    clearSaved(button, 'Change password');
    setBusy(button, true, 'Changing…');

    api('profile/password/', {
      method: 'POST',
      body: {
        current_password: $('#currentPassword').value,
        new_password: $('#newPassword').value,
        confirm_password: $('#confirmPassword').value
      }
    })
      .then(function () {
        form.reset();
        markSaved(button, 'Password changed');
      })
      .catch(function (error) {
        var shown = showServerErrors(error.errors, {
          current_password: 'currentPassword',
          new_password: 'newPassword',
          confirm_password: 'confirmPassword'
        });
        setFormError($('#passwordError'), shown ? 'Please fix the errors above.' : error.message);
        setBusy(button, false, 'Change password');
      });
  });

  $('#passwordForm').addEventListener('input', function () {
    clearSaved($('button[type="submit"]', this), 'Change password');
  });

  /* ---------- Checkout ---------- */

  function currentZone() {
    var zones = state.config.zones || [];
    for (var i = 0; i < zones.length; i += 1) {
      if (String(zones[i].id) === String(state.zoneId)) return zones[i];
    }
    return null;
  }

  function deliveryQuote(subtotal) {
    var zone = currentZone();
    var threshold = Number(state.config.free_delivery_threshold) || 0;
    if (!zone) return { fee: null, text: 'Select a zone', eta: '' };
    if (threshold > 0 && subtotal >= threshold) return { fee: 0, text: 'Free', eta: zone.eta };
    if (zone.fee === null || zone.fee === undefined) return { fee: null, text: 'Quoted by the shop', eta: zone.eta };
    return { fee: zone.fee, text: naira(zone.fee), eta: zone.eta };
  }

  function checkoutTotalText() {
    var subtotal = cartSubtotal();
    var quote = deliveryQuote(subtotal);
    return quote.fee === null ? naira(subtotal) + ' + delivery' : naira(subtotal + quote.fee);
  }

  function renderCheckoutSummary() {
    var subtotal = cartSubtotal();
    var quote = deliveryQuote(subtotal);
    var total = checkoutTotalText();
    $('#checkoutSummary').innerHTML =
      '<div><span>Subtotal</span><span>' + naira(subtotal) + '</span></div>' +
      '<div><span>Delivery</span><span>' + esc(quote.text) + '</span></div>' +
      '<div class="total"><span>Total</span><span>' + total + '</span></div>';
    $('#coZoneHint').textContent = quote.eta ? quote.eta + (quote.fee === null ? '' : ' · ' + quote.text) : '';
    renderTransferPanel();
  }

  /* Bank transfer and OPay: the account to pay, and the customer's own bank details. */

  function chosenPayment() {
    var payment = $('input[name="payment"]:checked', $('#checkoutForm'));
    return payment ? payment.value : 'pay_on_delivery';
  }

  // The account rows, each with a Copy button. rows is a list of {label, value}.
  function accountRows(rows) {
    return (rows || []).map(function (row) {
      return (
        '<div><dt>' + esc(row.label) + '</dt><dd>' + esc(row.value) +
          ' <button class="link-btn" type="button" data-copy="' + esc(row.value) + '">Copy</button></dd></div>'
      );
    }).join('');
  }

  function clearSenderFields() {
    ['senderBank', 'senderName', 'senderAccount', 'transferReference'].forEach(function (id) {
      $('#' + id).value = '';
    });
  }

  // Fill the delivery fields from a saved address.
  function applySavedAddress(id) {
    var address = findAddress(id);
    if (!address) return;
    $('#coName').value = address.recipient_name;
    $('#coPhone').value = address.phone;
    $('#coAddress').value = address.street;
    $('#coNote').value = address.note;
    $('#coZone').value = address.zone_id;
    state.zoneId = String(address.zone_id);
    renderCheckoutSummary();
  }

  // The "Deliver to" list: the saved addresses, then "New address".
  function renderSavedAddressPicker() {
    var row = $('#coSavedRow');
    if (!state.user || !state.addresses.length) {
      row.hidden = true;
      $('#coSaved').innerHTML = '';
      return;
    }
    $('#coSaved').innerHTML = state.addresses.map(function (address) {
      return '<option value="' + esc(address.id) + '">' + esc(address.label) + ' — ' + esc(address.street) + '</option>';
    }).join('') + '<option value="new">New address</option>';
    // Checkout starts on the address the customer marked "Use at checkout".
    var defaultAddress = state.addresses.filter(function (address) { return address.is_default; })[0] || state.addresses[0];
    $('#coSaved').value = String(defaultAddress.id);
    row.hidden = false;
    applySavedAddress($('#coSaved').value);
  }

  $('#coSaved').addEventListener('change', function () {
    if (this.value === 'new') {
      $('#coAddress').value = '';
      $('#coNote').value = '';
      $('#coName').focus();
      return;
    }
    applySavedAddress(this.value);
  });

  function renderTransferPanel() {
    var payments = state.config.payments || {};
    var details = (payments.transfer || {})[chosenPayment()];
    var panel = $('#transferPanel');
    if (!details) {
      panel.hidden = true;
      return;
    }
    $('#transferTitle').textContent = details.title;
    $('#transferAmount').textContent = checkoutTotalText();
    $('#transferExampleNote').hidden = !payments.details_are_examples;
    $('#transferAccount').innerHTML = accountRows(details.account);
    $('#transferSteps').innerHTML = details.steps.map(function (step) {
      return '<li>' + esc(step) + '</li>';
    }).join('');
    panel.hidden = false;
  }

  $$('input[name="payment"]', $('#checkoutForm')).forEach(function (radio) {
    radio.addEventListener('change', renderTransferPanel);
  });

  function openCheckout() {
    if (!state.cart.length) {
      showToast('Your cart is empty');
      return;
    }
    var zones = state.config.zones || [];
    $('#coZone').innerHTML = zones.map(function (zone) {
      return '<option value="' + esc(zone.id) + '"' + (String(zone.id) === String(state.zoneId) ? ' selected' : '') + '>' + esc(zone.label) + '</option>';
    }).join('');
    if (state.user) {
      $('#coName').value = state.user.name || '';
      $('#coPhone').value = state.user.phone || '';
    }
    $('input[name="payment"][value="pay_on_delivery"]').checked = true;
    clearSenderFields();
    clearErrors($('#checkoutForm'));
    renderCheckoutSummary();
    renderSavedAddressPicker();
    openDialog($('#checkoutModal'), $('#coName'));
  }

  function startCheckout() {
    if (!state.cart.length) return;
    if (state.user) {
      openCheckout();
      return;
    }
    state.checkoutAfterAuth = true;
    openAuth('login', 'Sign in or create an account to place your order. Your cart will be saved.');
  }

  $('#coZone').addEventListener('change', function () {
    state.zoneId = this.value;
    renderCheckoutSummary();
  });

  $('#checkoutForm').addEventListener('submit', function (event) {
    event.preventDefault();
    clearErrors($('#checkoutForm'));
    if (!requireFields([
      ['coName', 'Please enter your name.'],
      ['coPhone', 'Please enter a phone number.'],
      ['coAddress', 'Please enter your delivery address.']
    ])) return;

    var paymentMethod = chosenPayment();
    if (paymentMethod !== 'pay_on_delivery' && !requireFields([
      ['senderBank', 'Enter the bank or wallet you paid from.'],
      ['senderName', 'Enter the account name you paid from.'],
      ['senderAccount', 'Enter the account number you paid from.']
    ])) return;

    var button = $('#placeOrderBtn');
    setBusy(button, true, 'Placing your order…');

    api('orders/create/', {
      method: 'POST',
      body: {
        name: $('#coName').value.trim(),
        phone: $('#coPhone').value.trim(),
        address: $('#coAddress').value.trim(),
        note: $('#coNote').value.trim(),
        zone_id: Number($('#coZone').value),
        payment_method: paymentMethod,
        sender_bank: $('#senderBank').value.trim(),
        sender_name: $('#senderName').value.trim(),
        sender_account: $('#senderAccount').value.trim(),
        transfer_reference: $('#transferReference').value.trim()
      }
    })
      .then(function (data) {
        setCart({ items: [] });
        $('#coAddress').value = '';
        $('#coNote').value = '';
        clearSenderFields();
        openOrder(data.order, true);
        // The stock on the product cards has changed. Only the shop page has a product grid.
        if (isShopPage) loadProducts();
      })
      .catch(function (error) {
        if (error.status === 401) {
          state.checkoutAfterAuth = true;
          openAuth('login', 'Your session ended. Sign in again to place your order.');
          return;
        }
        var shown = showServerErrors(error.errors, {
          name: 'coName',
          phone: 'coPhone',
          address: 'coAddress',
          zone: 'coZone',
          sender_bank: 'senderBank',
          sender_name: 'senderName',
          sender_account: 'senderAccount',
          transfer_reference: 'transferReference'
        });
        setFormError($('#checkoutError'), shown ? 'Please fix the errors above.' : error.message);
      })
      .then(function () {
        setBusy(button, false, 'Place order');
      });
  });

  /* ---------- Order details ---------- */

  function openOrder(order, placed, returnToAccount) {
    var fee = order.delivery.fee === null ? 'Quoted by the shop' : order.delivery.fee === 0 ? 'Free' : naira(order.delivery.fee);
    var total = order.delivery.fee === null ? naira(order.total) + ' + delivery' : naira(order.total);

    $('#orderTag').textContent = placed ? 'Order placed' : 'Order';
    $('#orderTitle').textContent = order.order_number;

    var html = '';
    if (placed) {
      html += '<p class="dialog-sub">Thank you. We have your order and will confirm it with you on ' + esc(order.customer.phone) + '.</p>';
    }
    if (order.needs_restock) {
      html += '<p class="dialog-note">Some of these are not in stock yet. We will get them and call you before delivery.</p>';
    }
    html +=
      '<div class="order-meta">' +
        '<span class="status status-' + esc(order.status) + '">' + esc(order.status_label) + '</span>' +
        '<span>Placed ' + esc(formatDate(order.created_at)) + '</span>' +
      '</div>';
    html += '<ul class="order-items">' + order.items.map(function (item) {
      return (
        '<li>' +
          '<span>' + item.quantity + ' × ' + esc(item.name) + '<small>' + esc(item.brand) + ' · ' + esc(item.size) + '</small></span>' +
          '<span>' + naira(item.line_total) + '</span>' +
        '</li>'
      );
    }).join('') + '</ul>';
    html +=
      '<dl class="record">' +
        '<div><dt>Deliver to</dt><dd>' + esc(order.customer.name) + '<br>' + esc(order.customer.address) + '</dd></div>' +
        (order.customer.note ? '<div><dt>Note</dt><dd>' + esc(order.customer.note) + '</dd></div>' : '') +
        '<div><dt>Zone</dt><dd>' + esc(order.delivery.zone) + (order.delivery.eta ? ' · ' + esc(order.delivery.eta) : '') + '</dd></div>' +
        '<div><dt>Delivery fee</dt><dd>' + esc(fee) + '</dd></div>' +
        '<div><dt>Payment</dt><dd>' + esc(order.payment_method_label) + '</dd></div>' +
        '<div><dt>Total</dt><dd>' + esc(total) + '</dd></div>' +
      '</dl>';

    // Bank transfer and OPay: repeat the account to pay, and show what the customer told us.
    var payment = order.payment || {};
    var sender = payment.sender || {};
    var transfer = payment.transfer;
    if (transfer) {
      html +=
        '<div class="transfer">' +
          '<h3 class="sub-title">' + esc(transfer.title) + '</h3>' +
          '<p class="field-hint">If you have not paid yet, transfer <strong>' + esc(total) + '</strong> now and write your order number <strong>' + esc(order.order_number) + '</strong> as the reference.</p>' +
          '<dl class="record">' + accountRows(transfer.account) + '</dl>' +
        '</div>';
    }
    if (sender.bank) {
      html +=
        '<dl class="record"><div><dt>You paid from</dt><dd>' + esc(sender.bank) + ' · ' + esc(sender.name) + ' · ' + esc(sender.account) +
          (sender.reference ? '<br>Reference: ' + esc(sender.reference) : '') + '</dd></div></dl>';
    }
    $('#orderBody').innerHTML = html;

    var link = $('#orderWhatsApp');
    var message = 'Hello, I placed order ' + order.order_number + ' on your website. Total: ' + total + '.';
    if (transfer && sender.bank) {
      message += ' I paid by ' + order.payment_method_label + ' from ' + sender.bank + ' (' + sender.name + ', ' + sender.account + ').';
    }
    link.textContent = transfer ? 'Send payment receipt on WhatsApp' : 'Send on WhatsApp';
    if (state.config.whatsapp) {
      link.href = 'https://wa.me/' + state.config.whatsapp + '?text=' + encodeURIComponent(message);
      link.hidden = false;
    } else {
      link.hidden = true;
    }
    openDialog($('#orderModal'), null, returnToAccount ? function () { openDialog($('#accountModal')); } : null);
  }

  /* ---------- Message composer (WhatsApp) ---------- */

  function updateComposerLink() {
    var link = $('#composerWhatsApp');
    var message = $('#composerText').value;
    if (state.config.whatsapp) {
      link.href = 'https://wa.me/' + state.config.whatsapp + '?text=' + encodeURIComponent(message);
      link.hidden = false;
    } else {
      link.hidden = true;
    }
    $('#composerHint').textContent = state.config.whatsapp
      ? 'You can edit the message first. WhatsApp opens with it ready to send.'
      : 'You can edit the message first, then copy it and send it to us.';
  }

  function openComposer(title, message) {
    $('#composerTitle').textContent = title;
    $('#composerText').value = message;
    updateComposerLink();
    openDialog($('#composerModal'), $('#composerText'));
  }

  $('#composerText').addEventListener('input', updateComposerLink);

  $('#composerCopy').addEventListener('click', function () {
    var field = $('#composerText');

    function fallback() {
      field.focus();
      field.select();
      var copied = false;
      try { copied = document.execCommand('copy'); } catch (error) { copied = false; }
      showToast(copied ? 'Message copied' : 'Press Ctrl+C or Cmd+C to copy');
    }

    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(field.value).then(function () {
        showToast('Message copied');
      }, fallback);
    } else {
      fallback();
    }
  });

  /* ---------- Brand request and partnership ---------- */

  // Put the values into a template such as "Hello, I would like to request {brand}".
  // split/join writes the value exactly as typed. String.replace() would not: it reads "$$",
  // "$&" and "$'" in the value as instructions and the message comes out changed.
  function fillTemplate(template, values) {
    return Object.keys(values).reduce(function (text, key) {
      return text.split('{' + key + '}').join(values[key]);
    }, template);
  }

  if ($('#requestForm')) $('#requestForm').addEventListener('submit', function (event) {
    event.preventDefault();
    clearErrors(this);
    if (!requireFields([
      ['reqBrand', 'Please enter a brand name.'],
      ['reqContact', 'Please add a phone number or email.']
    ])) return;

    var template = (content.messages && content.messages.brandRequest) || 'Hello, I would like to request a brand: {brand}. {note} From: {contact}';
    var message = fillTemplate(template, {
      name: state.config.name,
      brand: $('#reqBrand').value.trim(),
      note: $('#reqNote').value.trim(),
      contact: $('#reqContact').value.trim()
    });
    openComposer('Brand request', message);
  });

  if ($('#partnerBtn')) $('#partnerBtn').addEventListener('click', function () {
    var template = (content.messages && content.messages.partnership) || 'Hello, I run {name} in {city}. I would like to discuss stocking your brand.';
    var message = fillTemplate(template, { name: state.config.name, city: state.config.city });
    openComposer('Partnership enquiry', message);
  });

  /* ---------- Clicks that apply to the whole page ---------- */

  document.addEventListener('click', function (event) {
    var target = event.target;

    if (target.closest('[data-close]')) {
      closeDialog(activeDialog);
      return;
    }

    var copy = target.closest('[data-copy]');
    if (copy) {
      copyText(copy.getAttribute('data-copy'));
      return;
    }

    var open = target.closest('[data-open]');
    if (open) {
      openProduct(open.getAttribute('data-open'));
      return;
    }

    var add = target.closest('[data-add]');
    if (add) {
      addToBag(add.getAttribute('data-add'), 1).catch(reportError);
      return;
    }

    var guide = target.closest('[data-guide]');
    if (guide) {
      openGuide(guide.getAttribute('data-guide'));
      return;
    }

    var policy = target.closest('[data-policy]');
    if (policy) {
      openPolicy(policy.getAttribute('data-policy'));
      return;
    }

    var filter = target.closest('[data-filter]');
    if (filter) {
      var filterType = filter.getAttribute('data-filter');
      if (isShopPage) {
        setCategory(filterType);
        goToShop();
      } else {
        goToShop(filterType === 'all' ? '' : 'type=' + encodeURIComponent(filterType));
      }
      return;
    }

    var brand = target.closest('[data-brand]');
    if (brand) {
      if (isShopPage) {
        showBrand(brand.getAttribute('data-brand'));
      } else {
        goToShop('brand=' + encodeURIComponent(brand.getAttribute('data-brand')));
      }
      return;
    }

    if (target.closest('[data-account]') || target.closest('#accountBtn')) {
      openAccount();
      return;
    }

    var increase = target.closest('[data-inc]');
    if (increase) {
      var incSlug = increase.getAttribute('data-inc');
      var incItem = findCartItem(incSlug);
      if (incItem) changeQuantity(incSlug, incItem.quantity + 1).catch(reportError);
      return;
    }

    var decrease = target.closest('[data-dec]');
    if (decrease) {
      var decSlug = decrease.getAttribute('data-dec');
      var decItem = findCartItem(decSlug);
      if (decItem) changeQuantity(decSlug, decItem.quantity - 1).catch(reportError);
      return;
    }

    var remove = target.closest('[data-remove]');
    if (remove) {
      var removeSlug = remove.getAttribute('data-remove');
      changeQuantity(removeSlug, 0).catch(reportError);
      return;
    }

    if (target.closest('#bagCheckout')) {
      startCheckout();
      return;
    }

    if (target.closest('#bagBrowse')) {
      closeDialog(activeDialog);
      goToShop();
      return;
    }

    var orderRow = target.closest('[data-order]');
    if (orderRow) {
      var fromAccount = activeDialog === $('#accountModal');
      api('orders/' + encodeURIComponent(orderRow.getAttribute('data-order')) + '/').then(function (data) {
        openOrder(data.order, false, fromAccount);
      }).catch(reportError);
    }
  });

  /* ---------- Filters, search, sort, menu ---------- */

  if (isShopPage) {
    $('#categoryPills').addEventListener('click', function (event) {
      var pill = event.target.closest('[data-category]');
      if (pill) setCategory(pill.getAttribute('data-category'));
    });

    $('#brandFilters').addEventListener('change', function (event) {
      var box = event.target.closest('[data-brand-filter]');
      if (!box) return;
      var name = box.getAttribute('data-brand-filter');
      if (box.checked) {
        if (state.brandFilter.indexOf(name) === -1) state.brandFilter.push(name);
      } else {
        state.brandFilter = state.brandFilter.filter(function (brand) { return brand !== name; });
      }
      loadProducts();
    });

    $('#searchInput').addEventListener('input', function () {
      state.query = this.value;
      window.clearTimeout(searchTimer);
      searchTimer = window.setTimeout(function () { loadProducts(); }, 250);
    });

    $('#sortSelect').addEventListener('change', function () {
      state.sort = this.value;
      loadProducts();
    });

    // The price boxes answer as the customer types, but only after a short pause.
    function priceTyped() {
      state.minPrice = wholeNumber($('#minPrice').value);
      state.maxPrice = wholeNumber($('#maxPrice').value);
      syncPricePresets();
      window.clearTimeout(searchTimer);
      searchTimer = window.setTimeout(function () { loadProducts(); }, 400);
    }
    $('#minPrice').addEventListener('input', priceTyped);
    $('#maxPrice').addEventListener('input', priceTyped);

    $$('[data-price]').forEach(function (button) {
      button.addEventListener('click', function () {
        var range = this.getAttribute('data-price').split('-');
        var min = wholeNumber(range[0]);
        var max = wholeNumber(range[1]);
        var alreadyOn = min === state.minPrice && max === state.maxPrice;
        state.minPrice = alreadyOn ? 0 : min; // pressing the same range again removes it
        state.maxPrice = alreadyOn ? 0 : max;
        syncShopControls();
        loadProducts();
      });
    });

    $('#inStockOnly').addEventListener('change', function () {
      state.inStockOnly = this.checked;
      loadProducts();
    });

    $('#clearFilters').addEventListener('click', clearFilters);
    $$('[data-clear-filters]').forEach(function (button) {
      button.addEventListener('click', clearFilters);
    });

    $('#loadMore').addEventListener('click', function () {
      loadProducts(true);
    });

    $('#filterToggle').addEventListener('click', function () {
      var open = $('#shopFilters').classList.toggle('is-open');
      this.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
  }

  $('#menuToggle').addEventListener('click', function () {
    var nav = $('#siteNav');
    var open = nav.classList.toggle('is-open');
    this.setAttribute('aria-expanded', open ? 'true' : 'false');
  });

  $$('#siteNav a').forEach(function (link) {
    link.addEventListener('click', function () {
      $('#siteNav').classList.remove('is-open');
      $('#menuToggle').setAttribute('aria-expanded', 'false');
    });
  });

  /* ---------- Start ---------- */

  function start() {
    if ($('#guidesGrid')) renderGuides();
    if ($('#brandGrid')) renderBrands();
    if (isShopPage) {
      readShopUrl();
      syncShopControls();
    }

    var configReady = api('config/').then(function (config) {
      state.config = config;
      applyConfig();
    });

    var sessionReady = api('auth/me/').then(function (data) {
      if (data.user) {
        state.user = data.user;
        state.cart = data.cart.items;
        saveGuestBag([]);
        return loadProfile();
      }
      return buildGuestCart();
    });
    firstSessionCall = sessionReady.catch(function () { /* reported below */ });

    var listing = isShopPage ? loadProducts() : Promise.resolve();

    Promise.all([configReady, sessionReady, loadBrands(), listing])
      .then(function () {
        updateAccountUi();
        refreshCartUi();
      })
      .catch(function (error) {
        if ($('#shopCount')) $('#shopCount').textContent = error.message;
        showToast(error.message);
      });
  }

  start();
})();
