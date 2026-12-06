const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

function element(value = '') {
    const listeners = {};
    return {
        value,
        hidden: false,
        textContent: '',
        dataset: {},
        style: {},
        listeners,
        classList: { toggle() {} },
        addEventListener(name, callback) {
            (listeners[name] ||= []).push(callback);
        },
        dispatch(name, event = {}) {
            (listeners[name] || []).forEach((callback) => callback(event));
        }
    };
}

function mapEnvironment() {
    const originInput = element();
    const destinationInput = element();
    const originToken = element();
    const destinationToken = element();
    const csrfToken = element('csrf-value');
    const formDistance = element();
    const mapDistance = element();
    const message = element();
    const retry = element();
    const tileStatus = element();
    const mapElement = element();
    const form = element();
    form.dataset.routePreviewUrl = '/viagens/previsualizar-rota/';
    form.dataset.tileUrl = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
    form.querySelector = (selector) => ({
        '#id_origem': originInput,
        '#id_destino': destinationInput,
        '#id_origem_localizacao': originToken,
        '#id_destino_localizacao': destinationToken,
        '[name="csrfmiddlewaretoken"]': csrfToken
    })[selector] || null;

    const elements = {
        'trip-route-form': form,
        'trip-route-preview-map': mapElement,
        'trip-form-route-distance': formDistance,
        'trip-route-preview-distance': mapDistance,
        'trip-route-preview-message': message,
        'trip-route-preview-retry': retry,
        'trip-route-preview-tile-status': tileStatus
    };
    const timers = new Map();
    let timerId = 0;
    const requests = [];
    const drawnRoutes = [];
    const map = {
        setView() { return this; },
        addLayer() {},
        removeLayer(layer) {
            const index = drawnRoutes.indexOf(layer);
            if (index >= 0) drawnRoutes.splice(index, 1);
        },
        fitBounds() {}
    };
    const tileLayer = { on() { return this; }, addTo() { return this; } };
    const leaflet = {
        map() { return map; },
        tileLayer() { return tileLayer; },
        geoJSON(geometry) {
            const layer = {
                geometry,
                addTo() { drawnRoutes.push(this); return this; },
                getBounds() { return []; }
            };
            return layer;
        },
        marker() {
            return { addTo() { return this; }, bindPopup() { return this; } };
        }
    };
    const document = { getElementById(id) { return elements[id] || null; } };
    const window = {
        L: leaflet,
        setTimeout(callback) { const id = ++timerId; timers.set(id, callback); return id; },
        clearTimeout(id) { timers.delete(id); }
    };
    const fetch = (url, options) => new Promise((resolve, reject) => {
        requests.push({ url, options, resolve, reject });
    });
    const source = fs.readFileSync(path.join(__dirname, '..', 'static', 'js', 'viagem-form-mapa.js'), 'utf8');
    vm.runInNewContext(source, { document, window, L: leaflet, fetch, AbortController, Intl, JSON });
    return {
        originInput, destinationInput, originToken, destinationToken,
        formDistance, mapDistance, message, retry, timers, requests, drawnRoutes
    };
}

function runNextTimer(environment) {
    const next = environment.timers.entries().next().value;
    assert.ok(next, 'expected a pending preview timer');
    environment.timers.delete(next[0]);
    next[1]();
}

function success(distance, routeName) {
    return {
        ok: true,
        async json() {
            return {
                distance_km: distance,
                geometry: { type: 'LineString', coordinates: [[0, 0], [1, 1]], routeName },
                origin: { name: routeName, lat: 0, lon: 0 },
                destination: { name: 'Destino', lat: 1, lon: 1 }
            };
        }
    };
}

function detailMapEnvironment({ missingLeaflet = false, invalidJson = false } = {}) {
    const status = element();
    status.hidden = true;
    const route = {
        tile_url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
        geometry: { type: 'LineString', coordinates: [[-42, -14], [-43, -19]] },
        origin: { lat: -14, lon: -42, name: '<b>Origem</b>' },
        destination: { lat: -19, lon: -43, name: 'Destino' }
    };
    const data = { textContent: invalidJson ? '{' : JSON.stringify(route) };
    const events = {};
    const markers = [];
    let tileUrl;
    let tileOptions;
    let drawnGeometry;
    const tileLayer = { on(event, callback) { events[event] = callback; }, addTo() {} };
    const map = { fitBounds() {}, invalidateSize() {} };
    const leaflet = {
        map() { return map; },
        tileLayer(url, options) { tileUrl = url; tileOptions = options; return tileLayer; },
        geoJSON(geometry) {
            drawnGeometry = geometry;
            return { addTo() { return this; }, getBounds() { return { isValid() { return true; } }; } };
        },
        marker(position) {
            return { addTo() { return this; }, bindPopup(popup) { markers.push({ position, popup }); } };
        }
    };
    const document = {
        getElementById(id) { return { 'trip-route-map': {}, 'trip-route-data': data, 'trip-route-map-status': status }[id]; },
        createElement() { return { textContent: '' }; }
    };
    const window = { L: missingLeaflet ? undefined : leaflet, setTimeout(callback) { callback(); } };
    const source = fs.readFileSync(path.join(__dirname, '..', 'static', 'js', 'viagem-mapa.js'), 'utf8');
    vm.runInNewContext(source, { document, window, JSON });
    return { status, events, markers, tileUrl, tileOptions, drawnGeometry };
}

test('trip details use the configured tile URL and preserve route and markers when tiles fail', () => {
    const environment = detailMapEnvironment();
    assert.equal(environment.tileUrl, 'https://tile.openstreetmap.org/{z}/{x}/{y}.png');
    assert.ok(environment.tileOptions.attribution.includes('OpenStreetMap contributors'));
    assert.ok(!environment.tileOptions.attribution.includes('openrouteservice'));
    assert.equal(environment.drawnGeometry.type, 'LineString');
    assert.equal(environment.markers.length, 2);
    assert.equal(environment.markers[0].popup.textContent, 'Origem: <b>Origem</b>');
    const tile = { style: {} };
    environment.events.tileerror({ tile });
    assert.equal(tile.style.visibility, 'hidden');
    assert.equal(environment.status.hidden, false);
    assert.ok(environment.status.textContent.includes('marcadores da rota continuam visíveis'));
    assert.equal(environment.markers.length, 2);
});

test('trip details explain a missing map library or invalid cached JSON without throwing', () => {
    for (const options of [{ missingLeaflet: true }, { invalidJson: true }]) {
        const environment = detailMapEnvironment(options);
        assert.equal(environment.status.hidden, false);
        assert.ok(environment.status.textContent.includes('demais dados da viagem continuam disponíveis'));
        assert.equal(environment.markers.length, 0);
    }
});

test('automatic route preview ignores a delayed response for older city selections', async () => {
    const environment = mapEnvironment();
    environment.originInput.value = 'Guanambi – BA';
    environment.originToken.value = 'origin-token-1';
    environment.originInput.dispatch('cityselected');
    environment.destinationInput.value = 'Belo Horizonte – MG';
    environment.destinationToken.value = 'destination-token';
    environment.destinationInput.dispatch('cityselected');
    runNextTimer(environment);

    assert.equal(environment.requests.length, 1);
    assert.equal(environment.requests[0].options.method, 'POST');
    assert.equal(environment.requests[0].options.headers['X-CSRFToken'], 'csrf-value');

    environment.originToken.value = '';
    environment.originInput.dispatch('input');
    environment.originInput.value = 'Guanambi – BA';
    environment.originToken.value = 'origin-token-2';
    environment.originInput.dispatch('cityselected');
    runNextTimer(environment);
    assert.equal(environment.requests.length, 2);

    environment.requests[0].resolve(success(111.11, 'old route'));
    await new Promise(setImmediate);
    assert.notEqual(environment.formDistance.textContent, '111,11 km');

    environment.requests[1].resolve(success(222.22, 'current route'));
    await new Promise(setImmediate);
    assert.equal(environment.formDistance.textContent, '222,22 km');
    assert.equal(environment.mapDistance.textContent, '222,22 km');
    assert.equal(environment.drawnRoutes.length, 1);
    assert.equal(environment.drawnRoutes[0].geometry.routeName, 'current route');
});

test('city autocomplete notifies the route preview when a city is selected', async () => {
    const input = element('Guanambi');
    const token = element();
    const wrapper = element();
    const list = element();
    const events = [];
    input.name = 'origem';
    input.dataset.citySuggestionsUrl = '/viagens/sugestoes-cidades/';
    input.parentElement = wrapper;
    input.closest = (selector) => selector === 'form' ? form : wrapper;
    input.setAttribute = () => {};
    input.insertAdjacentElement = () => {};
    input.dispatchEvent = (event) => { events.push(event); return true; };
    const form = { querySelector: () => token };
    list.setAttribute = () => {};
    list.replaceChildren = () => {};
    list.appendChild = () => {};
    const document = {
        querySelectorAll: () => [input],
        createElement: () => list,
        addEventListener() {}
    };
    const window = {
        location: { origin: 'http://localhost' },
        setTimeout(callback) { callback(); return 1; },
        clearTimeout() {}
    };
    const fetch = async () => ({
        ok: true,
        async json() {
            return {
                auto_select: true,
                suggestions: [{ label: 'Guanambi – BA', token: 'signed-city-token' }]
            };
        }
    });
    const CustomEventMock = function (type, options) {
        this.type = type;
        this.detail = options.detail;
        this.bubbles = options.bubbles;
    };
    const source = fs.readFileSync(path.join(__dirname, '..', 'static', 'js', 'viagem-autocomplete.js'), 'utf8');
    vm.runInNewContext(source, {
        document, window, fetch, URL, URLSearchParams, AbortController, CustomEvent: CustomEventMock
    });
    await new Promise(setImmediate);

    assert.equal(input.value, 'Guanambi – BA');
    assert.equal(token.value, 'signed-city-token');
    assert.equal(events.length, 1);
    assert.equal(events[0].type, 'cityselected');
});
