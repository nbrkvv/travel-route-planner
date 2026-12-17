// Load the SDK only when a new or saved walk is opened.
let mapsReady
async function loadYandexMaps() {
  const response = await fetch('/api/v1/map-config')
  if (!response.ok) throw new Error('Map configuration unavailable')
  const {apiKey} = await response.json()
  if (!apiKey) return null

  return new Promise((resolve, reject) => {
    const script = document.createElement('script')
    const timeout = setTimeout(fail, 15000)
    function fail() {
      clearTimeout(timeout)
      script.remove()
      reject(new Error('Yandex Maps unavailable'))
    }
    script.src = 'https://api-maps.yandex.ru/2.1/?lang=ru_RU&apikey=' + encodeURIComponent(apiKey)
    script.onerror = fail
    script.onload = () => {
      if (!window.ymaps?.ready) return fail()
      window.ymaps.ready(() => {
        clearTimeout(timeout)
        resolve(window.ymaps)
      }, fail)
    }
    document.head.append(script)
  })
}

class WalkMap extends HTMLElement {
  disconnectedCallback() {
    this.request?.abort()
    this.map?.destroy()
    this.map = null
  }

  async show({plan, ticket}, anchors) {
    const {query, stops} = plan
    const {start, finish} = query
    const points = [anchors[start], ...stops.map(s => [s.lat, s.lon]), anchors[finish]]
    const loop = start === finish
    this.innerHTML = `
      <div class="map-header">
        <strong></strong>
        <a target="_blank" rel="noopener noreferrer">Открыть в Яндекс Картах ↗</a>
      </div>
      <div class="map-canvas" role="region" aria-label="Карта прогулки">Загружаем карту…</div>
      <p role="status"></p>`
    this.querySelector('strong').textContent = loop ? start + ' · круговой маршрут' : start + ' → ' + finish
    this.querySelector('a').href = 'https://yandex.ru/maps/?mode=routes&rtt=pd&rtext=' +
      points.map(point => point.join(',')).join('~')
    const canvas = this.querySelector('.map-canvas')
    const status = this.querySelector('p')
    try {
      mapsReady ??= loadYandexMaps().catch(error => {
        mapsReady = null
        throw error
      })
      const ymaps = await mapsReady
      if (!this.isConnected) return
      if (!ymaps) {
        canvas.hidden = true
        status.textContent = 'Для встроенной карты нужен ключ Яндекс Карт. Маршрут доступен по ссылке выше.'
        return
      }
      canvas.replaceChildren()
      const map = this.map = new ymaps.Map(canvas, {
        center: points[0], zoom: 14, controls: ['zoomControl', 'fullscreenControl']
      })
      map.behaviors.disable('scrollZoom')
      const pins = [
        [loop ? 'С/Ф' : 'С', (loop ? 'Старт и финиш' : 'Старт') + ' · ' + start],
        ...stops.map((stop, i) => [String(i + 1), stop.name])
      ]
      if (!loop) pins.push(['Ф', 'Финиш · ' + finish])
      pins.forEach(([label, name], index) => {
        const station = index === 0 || index === points.length - 1
        map.geoObjects.add(new ymaps.Placemark(points[index], {
          iconContent: label, hintContent: name, balloonContent: name
        }, {
          preset: station ? 'islands#orangeStretchyIcon' : 'islands#darkGreenCircleIcon'
        }))
      })
      // Keep the stop order visible even if the routing service is unavailable.
      const guide = new ymaps.Polyline(points, {}, {
        strokeColor: '#146452', strokeWidth: 4, strokeStyle: 'shortdash',
        interactivityModel: 'default#transparent'
      })
      map.geoObjects.add(guide)
      const fit = () => map.setBounds(map.geoObjects.getBounds(), {
        checkZoomRange: true, zoomMargin: [58, 42, 40, 42]
      })
      fit()
      status.textContent = 'Прокладываем пеший маршрут…'
      this.request = new AbortController()
      try {
        const response = await fetch('/api/v1/walking-route', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({plan, ticket}), signal: this.request.signal
        })
        const route = await response.json()
        if (!this.isConnected) return
        if (!response.ok) {
          const reason = response.status === 503 ? route.detail : 'Путь по улицам недоступен.'
          status.textContent = reason + ' Пунктир показывает порядок остановок.'
          return
        }
        guide.geometry.setCoordinates(route.points)
        guide.options.set({strokeStyle: 'solid', strokeWidth: 5})
        const km = (route.meters / 1000).toLocaleString('ru-RU', {maximumFractionDigits: 2})
        const minutes = Math.ceil(route.seconds / 60)
        const duration = minutes < 60 ? minutes + ' мин' : Math.floor(minutes / 60) + ' ч ' + minutes % 60 + ' мин'
        status.textContent = `Пешком · ${km} км · ${duration} без остановок`
        fit()
      } catch {
        if (this.isConnected) status.textContent = 'Путь по улицам недоступен. Пунктир показывает порядок остановок.'
      }
    } catch {
      if (!this.isConnected) return
      this.map?.destroy()
      this.map = null
      canvas.hidden = true
      status.textContent = 'Не удалось загрузить карту. Откройте маршрут по ссылке выше или воспользуйтесь списком остановок.'
    }
  }
}
customElements.define('walk-map', WalkMap)
