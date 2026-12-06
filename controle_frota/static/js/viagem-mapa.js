(function () {
    const dataElement = document.getElementById('trip-route-data');
    const mapElement = document.getElementById('trip-route-map');
    if (!mapElement) return;
    const tileStatus = document.getElementById('trip-route-map-status');
    function showFailure(message) {
        if (tileStatus) {
            tileStatus.textContent = message;
            tileStatus.hidden = false;
        }
    }
    if (!dataElement || !window.L) {
        showFailure('Não foi possível carregar o mapa. Os demais dados da viagem continuam disponíveis nesta página.');
        return;
    }

    try {
        const route = JSON.parse(dataElement.textContent);
        if (!route.tile_url || !route.origin || !route.destination || !route.geometry) throw new Error('Incomplete route');
        const leaflet = window.L;
        const map = leaflet.map(mapElement, { scrollWheelZoom: false });
        const tileLayer = leaflet.tileLayer(route.tile_url, {
            maxZoom: 19,
            attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'
        });
        tileLayer.on('tileerror', function (event) {
            if (event.tile) event.tile.style.visibility = 'hidden';
            showFailure('Não foi possível carregar o mapa de fundo. O traçado e os marcadores da rota continuam visíveis.');
        });
        tileLayer.addTo(map);

        const path = leaflet.geoJSON(route.geometry, {
            style: { color: '#1f6f5c', weight: 5, opacity: 0.85 }
        }).addTo(map);
        const bounds = path.getBounds();
        if (!bounds.isValid()) throw new Error('Invalid geometry');
        for (const [label, city] of [['Origem', route.origin], ['Destino', route.destination]]) {
            const popup = document.createElement('span');
            popup.textContent = label + ': ' + city.name;
            leaflet.marker([city.lat, city.lon]).addTo(map).bindPopup(popup);
        }
        map.fitBounds(bounds, { padding: [24, 24] });
        window.setTimeout(function () { map.invalidateSize(); }, 0);
    } catch (error) {
        showFailure('Não foi possível exibir a rota no mapa. Os demais dados da viagem continuam disponíveis nesta página.');
    }
}());
