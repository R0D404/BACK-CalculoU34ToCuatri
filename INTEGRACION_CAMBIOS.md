# Documento de Integración Full-Stack (Backend + Frontend)

Resumen técnico de los ajustes realizados para integrar el Backend (`BACK-CalculoU34ToCuatri`) con el Frontend (`HydroTerra`) en ejecución real contra PostgreSQL + PostGIS.

---

## 1. Cambios en el Repositorio Backend (`BACK-CalculoU34ToCuatri`)

### Dependencias y Arranque
- **`requirements.txt`**:
  - Se cambió `pydantic>=2.8.0` por `pydantic[email]>=2.8.0` (requerido por `EmailStr` en `app/schemas/auth.py`).
  - Se fijó `bcrypt==4.0.1` junto a `passlib[bcrypt]>=1.7.4` para evitar errores de incompatibilidad de `passlib` con `bcrypt>=4.1`.
- **`docker-compose.yml`**:
  - Se añadió `healthcheck` (`pg_isready`) al servicio `db` y `condition: service_healthy` en `api` para evitar fallos en el primer arranque.
- **`app/core/config.py`**:
  - Migrado a `ConfigDict` (Pydantic v2).
- **`app/core/database.py`**:
  - `init_db()` habilita PostGIS, crea todas las tablas, aplica `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` para columnas nuevas y siembra el usuario administrador inicial (`FIRST_SUPERUSER_EMAIL` / `FIRST_SUPERUSER_PASSWORD`).

### Modelos, Esquemas y Endpoints (Dev 1 + Dev 2)
- **Auth y Auditoría (`app/models/user.py`, `app/schemas/auth.py`, `app/api/v1/auth.py`)**:
  - Campos `department` y `last_login` en `User` (actualización automática de `last_login` al iniciar sesión).
  - Contraseña opcional por defecto (`Temporal123!`) al crear usuario desde el panel Admin si no se envía explícitamente.
  - Nuevos endpoints: `POST /api/v1/auth/logout` y `GET /api/v1/auth/audit-simulations`.
- **Parcelas y Agronomía (`app/models/parcel.py`, `app/schemas/parcel.py`, `app/api/v1/parcels.py`)**:
  - Campos territoriales y de trazabilidad en `Parcel`: `reference_code`, `municipality`, `region`, `elevation_msl`, `provenance`, `center` (vía `ST_Centroid`), `owner_name`, `latest_soil_crop`.
  - Campos agronómicos completos en `SoilCrop`: `soil_type`, `permeability`, `vegetative_cover_percent`, `surface_conditions`, `notes`.
  - Historial enriquecido (`changed_by_name`, `changed_by_role`, soporte de `reason` en `PUT /parcels/{id}`).
- **Lluvias y Estaciones (`app/models/rainfall.py`, `app/schemas/rainfall.py`, `app/api/v1/rainfall.py`)**:
  - Campos completos en `WeatherStation` (`municipality`, `state`, `altitude_m`, `is_active`, `operator`, `description`) y `PATCH /api/v1/rainfall/stations/{id}/deactivate`.
  - Campos completos en `RainfallEvent` (`ended_at`, `parcel_id`, `notes`, `station_name`, `parcel_name`) y `PUT /api/v1/rainfall/events/{id}`.
- **Simulaciones, Capas PNG+BBox, Riesgos y DEM 3D (`app/models/simulation.py`, `app/services/simulation_service.py`, `app/api/v1/simulations.py`)**:
  - RBAC (`Depends(require_roles(...))`) aplicado en todos los endpoints de simulaciones.
  - Endpoints implementados para integración:
    - `GET /api/v1/simulations` y `POST /api/v1/simulations`
    - `GET /api/v1/simulations/history`
    - `GET /api/v1/simulations/{id}/layers` (entrega imagen raster PNG en Base64 + `bbox` + `parcelPolygon` + `flowPaths` GeoJSON)
    - `GET /api/v1/simulations/{id}/risk` (zonas de riesgo, puntos de desbordamiento y parcelas colindantes reales vía PostGIS `ST_Intersects`)
    - `GET /api/v1/simulations/dem/{parcel_id}/mesh-3d` (malla 128×128 del DEM subido o malla preliminar derivada del BBox de la parcela si aún no se sube `.tif`).
- **Comparativas y Reportes (`app/api/v1/comparison.py`, `app/api/v1/reports.py`, `app/api/v1/router.py`)**:
  - Nuevo router `/api/v1/comparison` (`GET /scenarios`, `POST /evaluate`).
  - Nuevos endpoints en `/api/v1/reports` con RBAC: `GET /`, `POST /`, `POST /preview` (además de `POST /compare` y `POST /export`).

---

## 2. Cambios en el Repositorio Frontend (`HydroTerra`)

### Resolución de Ramas y Dependencias
- En GitHub se recomienda:
  1. Crear `main` desde `feat/dev1-base-ui` (`20771bd`) y cambiar la rama por defecto a `main` (reemplazando `feature/frontend2-lluvias-reportes`, que tenía un carpetado antiguo en raíz).
  2. Mergear `feat/dev2-hydrology` → `main`.
  3. Actualizar `feat/dev3-terrain3d` contra `main`, resolver el conflicto de `frontend/package-lock.json` ejecutando `npm install` dentro de `frontend/` y hacer merge a `main`.

### Adaptación de Servicios y Fixes de UI (`frontend/src/`)
- **Autenticación y Sesión (`shared/stores/useAuthStore.ts`, `shared/services/apiClient.ts`, `features/auth/services/authService.ts`)**:
  - Almacenamiento del `access_token` JWT en memoria + `sessionStorage` (fuera de entorno `test` para conservar sesión al recargar con `F5` sin usar `localStorage`).
  - Inyección automática de `Authorization: Bearer <token>` en `httpRequest` y soporte para `FormData`.
  - Mapeo bidireccional de los 5 roles (`admin`, `agricultural_technician` ↔ `technician`, `hydrological_analyst` ↔ `analyst`, `agricultural_producer` ↔ `producer`, `consultation_user` ↔ `viewer`).
  - En `ENV_CONFIG.useMocks`, `import.meta.env.MODE === 'test'` mantiene mocks activos durante `npm run test` aunque `.env` tenga `VITE_USE_MOCKS=false`.
- **Admin, Parcelas, Lluvias, Comparativas y Terreno 3D**:
  - `adminService.ts`: conectado a `/api/v1/auth/users`, `/api/v1/auth/backups` y `/api/v1/auth/audit-simulations`.
  - `parcelsService.ts`: mapeo completo `ParcelOut` ↔ `Parcel`, `SoilCrop` ↔ `ParcelAgronomy`, historial y reasignación de productor.
  - `rainfallService.ts` + `useStations.ts`: conectado a `/api/v1/rainfall/stations`, `/events`, `/events/bulk-import` (envío CSV por `FormData`), y `getPrecipitacionReciente` conectado a eventos reales (sin datos ficticios cuando la estación es nueva).
  - `comparisonService.ts`: `getParcelasComparison` conectado a `/api/v1/parcels/`.
  - `terrainService.ts` + `DemImportModal.tsx`: conectado a `/api/v1/parcels/{id}`, `/api/v1/simulations/dem/{id}/mesh-3d` y subida real de DEM `.tif` a `POST /api/v1/simulations/dem/upload/{id}`.
  - **Fixes visuales/UX**:
    - `EventoLluviaForm.tsx`: reseteo limpio de campos numéricos (`precipitacion_mm`, `intensidadMax_mmh`) tras guardar evento.
    - `ParcelExplorerPage.tsx`: ajuste de ancho del buscador flotante (`w-[230px] xl:w-[270px]`) para evitar solapamiento con el selector `Mapa base`.
    - `DashboardPage.tsx`: KPIs de Administrador (`Usuarios registrados`, `Auditorías registradas`, `Respaldos registrados`) conectados a datos reales del Backend.
    - `ParcelDigitizePage.tsx` y `StationMap.tsx`: agregado `try/catch` en la inicialización de `maplibregl.Map` para degradar con aviso claro si el navegador tiene WebGL deshabilitado en lugar de romper la ruta completa.
    - `mapboxDrawAdapter.ts`, `geometry.ts` y `ParcelDigitizePage.tsx`: eliminado el vértice temporal del cursor durante `draw_polygon`, deduplicación de vértices repetidos al cerrar con doble clic/primer vértice, y agregado botón explícito **"Cerrar polígono"**.
    - Mensajes toast actualizados en `ParcelDigitizePage.tsx`, `ParcelImportPage.tsx` y `AgronomyFormPanel.tsx`.
