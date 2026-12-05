(function () {
    const dataElement = document.getElementById('trip-route-data');
    const mapElement = document.getElementById('trip-route-map');
    if (!dataElement || !mapElement || !window.L) return;

    const route = JSON.parse(dataElement.textContent);
    const map = L.map(mapElement, { scrollWheelZoom: false });
    const tileLayer = L.tileLayer(route.tile_url, {
        maxZoom: 19,
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> · Route <a href="https://openrouteservice.org/">openrouteservice by HeiGIT</a>'
    });
    const tileStatus = document.getElementById('trip-route-map-status');
    tileLayer.on('tileerror', function (event) {
        if (event.tile) event.tile.style.visibility = 'hidden';
        if (tileStatus) tileStatus.hidden = false;
    });
    tileLayer.addTo(map);

    const path = L.geoJSON(route.geometry, {
        style: { color: '#1f6f5c', weight: 5, opacity: 0.85 }
    }).addTo(map);
    L.marker([route.origin.lat, route.origin.lon]).addTo(map)
        .bindPopup('Origem: ' + route.origin.name);
    L.marker([route.destination.lat, route.destination.lon]).addTo(map)
        .bindPopup('Destino: ' + route.destination.name);
    map.fitBounds(path.getBounds(), { padding: [24, 24] });
    window.setTimeout(function () { map.invalidateSize(); }, 0);
}());
