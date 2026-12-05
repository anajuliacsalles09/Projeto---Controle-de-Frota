(function () {
    const form = document.getElementById('trip-route-form');
    const mapElement = document.getElementById('trip-route-preview-map');
    if (!form || !mapElement || !window.L) return;

    const originInput = form.querySelector('#id_origem');
    const destinationInput = form.querySelector('#id_destino');
    const originToken = form.querySelector('#id_origem_localizacao');
    const destinationToken = form.querySelector('#id_destino_localizacao');
    const formDistance = document.getElementById('trip-form-route-distance');
    const mapDistance = document.getElementById('trip-route-preview-distance');
    const message = document.getElementById('trip-route-preview-message');
    const retryButton = document.getElementById('trip-route-preview-retry');
    const tileStatus = document.getElementById('trip-route-preview-tile-status');
    if (!originInput || !destinationInput || !originToken || !destinationToken) return;

    const map = L.map(mapElement, { scrollWheelZoom: false }).setView([-14.235, -51.925], 4);
    const tiles = L.tileLayer(form.dataset.tileUrl, {
        maxZoom: 19,
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> · Route <a href="https://openrouteservice.org/">openrouteservice by HeiGIT</a>'
    });
    tiles.on('tileerror', function (event) {
        if (event.tile) event.tile.style.visibility = 'hidden';
        if (tileStatus) tileStatus.hidden = false;
    });
    tiles.addTo(map);

    let routeLayers = [];
    let debounceTimer = null;
    let controller = null;
    let requestSequence = 0;

    function setMessage(text, loading, allowRetry) {
        message.textContent = text || '';
        message.hidden = !text;
        message.classList.toggle('is-loading', Boolean(loading));
        retryButton.hidden = !allowRetry;
    }

    function setDistance(text) {
        formDistance.textContent = text;
        mapDistance.textContent = text;
    }

    function clearRoute() {
        routeLayers.forEach(function (layer) { map.removeLayer(layer); });
        routeLayers = [];
    }

    function drawRoute(route) {
        clearRoute();
        const path = L.geoJSON(route.geometry, {
            style: { color: '#1f6f5c', weight: 5, opacity: 0.85 }
        }).addTo(map);
        routeLayers.push(path);
        routeLayers.push(L.marker([route.origin.lat, route.origin.lon]).addTo(map)
            .bindPopup('Origem: ' + route.origin.name));
        routeLayers.push(L.marker([route.destination.lat, route.destination.lon]).addTo(map)
            .bindPopup('Destino: ' + route.destination.name));
        map.fitBounds(path.getBounds(), { padding: [24, 24] });
    }

    function invalidatePendingPreview() {
        window.clearTimeout(debounceTimer);
        requestSequence += 1;
        if (controller) controller.abort();
        controller = null;
        clearRoute();
        setDistance('Selecione as cidades nas sugestões.');
        setMessage('Selecione origem e destino na lista de cidades.', false, false);
    }

    async function requestPreview(sequence) {
        if (sequence !== requestSequence) return;
        if (!originToken.value || !destinationToken.value) {
            setMessage('Selecione origem e destino na lista de cidades.', false, false);
            return;
        }

        controller = new AbortController();
        const currentController = controller;
        setMessage('Calculando a rota rodoviária…', true, false);
        try {
            const response = await fetch(form.dataset.routePreviewUrl, {
                method: 'POST',
                credentials: 'same-origin',
                headers: {
                    'Accept': 'application/json',
                    'Content-Type': 'application/json',
                    'X-CSRFToken': form.querySelector('[name="csrfmiddlewaretoken"]').value
                },
                body: JSON.stringify({
                    origem: originInput.value,
                    destino: destinationInput.value,
                    origem_localizacao: originToken.value,
                    destino_localizacao: destinationToken.value
                }),
                signal: currentController.signal
            });
            const data = await response.json();
            if (sequence !== requestSequence) return;
            if (!response.ok) throw new Error(data.error || 'Não foi possível calcular a rota.');

            drawRoute(data);
            const distance = new Intl.NumberFormat('pt-BR', {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2
            }).format(data.distance_km) + ' km';
            setDistance(distance);
            setMessage('', false, false);
        } catch (error) {
            if (sequence !== requestSequence || error.name === 'AbortError') return;
            setMessage(error.message || 'Serviço de rotas indisponível. Tente novamente.', false, true);
            setDistance('Indisponível');
        } finally {
            if (sequence === requestSequence && controller === currentController) controller = null;
        }
    }

    function schedulePreview(delay) {
        window.clearTimeout(debounceTimer);
        if (controller) controller.abort();
        controller = null;
        requestSequence += 1;
        const sequence = requestSequence;
        if (!originToken.value || !destinationToken.value) {
            setMessage('Selecione origem e destino na lista de cidades.', false, false);
            return;
        }
        debounceTimer = window.setTimeout(function () {
            requestPreview(sequence);
        }, delay);
    }

    [originInput, destinationInput].forEach(function (input) {
        input.addEventListener('input', invalidatePendingPreview);
        input.addEventListener('cityselected', function () { schedulePreview(250); });
    });
    retryButton.addEventListener('click', function () { schedulePreview(0); });
    if (originToken.value && destinationToken.value) schedulePreview(0);
}());
