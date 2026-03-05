"""
Route Planner PoC - TMap API 검증용 데모 서버

검증 대상:
1. 자동차 경로안내 API → LineString 획득
2. POI 경로 반경 검색 API → 경로 상 휴게소/충전소 검색

사용법:
  TMAP_APP_KEY=your_key python3 app.py
"""

import os
import json
import requests
from flask import Flask, request, jsonify, send_from_directory

app = Flask(__name__, static_folder="static")

TMAP_APP_KEY = os.environ.get("TMAP_APP_KEY", "")
TMAP_BASE = "https://apis.openapi.sk.com"


@app.route("/")
def index():
    return send_from_directory("static", "index.html")


@app.route("/api/route", methods=["POST"])
def get_route():
    """1단계: 출발지→목적지 경로 조회 → LineString + 고속도로 구간 추출"""
    if not TMAP_APP_KEY:
        return jsonify({"error": "TMAP_APP_KEY 환경변수가 설정되지 않았습니다."}), 500

    body = request.json
    tmap_body = {
        "startX": body["startX"],
        "startY": body["startY"],
        "endX": body["endX"],
        "endY": body["endY"],
        "reqCoordType": "WGS84GEO",
        "resCoordType": "WGS84GEO",
        "searchOption": body.get("searchOption", "4"),  # 프론트에서 선택한 옵션 (기본: 고속도로 우선)
        "trafficInfo": "Y",
    }

    resp = requests.post(
        f"{TMAP_BASE}/tmap/routes?version=1",
        headers={"appKey": TMAP_APP_KEY, "Content-Type": "application/json"},
        json=tmap_body,
        timeout=10,
    )

    if resp.status_code != 200:
        return jsonify({"error": f"TMap 경로 API 오류: {resp.status_code}", "detail": resp.text}), resp.status_code

    data = resp.json()
    features = data.get("features", [])

    # 전체 경로 좌표 + 고속도로 구간 분리
    all_coords = []
    highway_coords = []
    has_highway = False
    total_distance = 0
    total_time = 0

    for feat in features:
        geom = feat.get("geometry", {})
        props = feat.get("properties", {})

        # Point (경유 포인트)에서 총 거리/시간 추출
        if geom.get("type") == "Point":
            if "totalDistance" in props:
                total_distance = props["totalDistance"]
            if "totalTime" in props:
                total_time = props["totalTime"]

        # LineString (경로 구간)
        if geom.get("type") == "LineString":
            coords = geom.get("coordinates", [])
            all_coords.extend(coords)

            road_type = props.get("roadType", -1)
            if road_type == 0:  # 0 = 고속도로
                has_highway = True
                highway_coords.extend(coords)

    # TMap LineString 포맷: "경도,위도_경도,위도_..."
    highway_linestring = "_".join(f"{c[0]},{c[1]}" for c in highway_coords) if highway_coords else ""

    return jsonify({
        "hasHighway": has_highway,
        "totalDistance": total_distance,
        "totalTime": total_time,
        "allCoords": all_coords,
        "highwayCoords": highway_coords,
        "highwayLineString": highway_linestring,
        "highwayCoordsCount": len(highway_coords),
        "allCoordsCount": len(all_coords),
    })


@app.route("/api/poi-search", methods=["POST"])
def poi_search():
    """2단계: LineString 기반 POI 경로 반경 검색 (휴게소/충전소)

    TMap API: POST /tmap/poi/findPoiRoute?version=1.0
    필수: startX, startY, endX, endY, lineString
    옵션: searchCategory(C01=휴게소, C03=EV충전소), searchKeyword, radius, count
    """
    if not TMAP_APP_KEY:
        return jsonify({"error": "TMAP_APP_KEY 환경변수가 설정되지 않았습니다."}), 500

    body = request.json
    linestring = body.get("lineString", "")
    keyword = body.get("keyword", "휴게소")
    category = body.get("category", "")  # C01=휴게소, C03=EV충전소
    radius = body.get("radius", "2")
    direction = body.get("direction", "right")  # right=진행방향, all=양방향
    start_x = body.get("startX", "")
    start_y = body.get("startY", "")
    end_x = body.get("endX", "")
    end_y = body.get("endY", "")

    if not linestring:
        return jsonify({"error": "lineString이 비어있습니다."}), 400

    # LineString 샘플링
    points = linestring.split("_")
    original_count = len(points)
    max_points = 50
    if len(points) > max_points:
        step = max(1, len(points) // max_points)
        sampled = [points[i] for i in range(0, len(points), step)]
        if sampled[-1] != points[-1]:
            sampled.append(points[-1])
        linestring = "_".join(sampled)
        points = sampled

    debug_info = {
        "originalPoints": original_count,
        "sampledPoints": len(points),
        "lineStringLength": len(linestring),
        "url": f"{TMAP_BASE}/tmap/poi/findPoiRoute?version=1.0",
    }

    headers_common = {
        "appKey": TMAP_APP_KEY,
        "Accept": "application/json",
    }

    # JSON body 구성 (공식 문서 기준)
    # 필수: startX, startY, endX, endY, userX, userY, lineString
    json_body = {
        "startX": float(start_x),
        "startY": float(start_y),
        "endX": float(end_x),
        "endY": float(end_y),
        "userX": float(start_x),   # 사용자 현재 위치 = 출발지로 설정
        "userY": float(start_y),
        "reqCoordType": "WGS84GEO",
        "resCoordType": "WGS84GEO",
        "radius": int(float(radius)),
        "direction": direction,  # right=진행방향 우측(진입가능), all=양방향
        "count": 50,
        "sort": "distance",
        "poiGroupYn": "N",
        "lineString": linestring,
    }
    # searchType + searchKeyword/searchCategory
    if category:
        json_body["searchType"] = "category"
        json_body["searchCategory"] = category
    else:
        json_body["searchType"] = "keyword"
        json_body["searchKeyword"] = keyword

    debug_info["sentParams"] = {k: v for k, v in json_body.items() if k != "lineString"}

    # POST JSON (공식 문서 방식)
    resp = requests.post(
        f"{TMAP_BASE}/tmap/poi/findPoiRoute?version=1",
        headers={**headers_common, "Content-Type": "application/json"},
        json=json_body,
        timeout=15,
    )
    debug_info["attempt1"] = f"POST json sampled({len(points)}pts) → {resp.status_code}"
    debug_info["attempt1_body"] = resp.text[:500]

    # 실패 시: 전체 LineString으로 재시도
    if resp.status_code != 200:
        full_linestring = body.get("lineString", "")
        json_body_full = {**json_body, "lineString": full_linestring}
        resp = requests.post(
            f"{TMAP_BASE}/tmap/poi/findPoiRoute?version=1",
            headers={**headers_common, "Content-Type": "application/json"},
            json=json_body_full,
            timeout=30,
        )
        debug_info["attempt2"] = f"POST json full({original_count}pts) → {resp.status_code}"
        debug_info["attempt2_body"] = resp.text[:500]

    if resp.status_code != 200:
        return jsonify({
            "error": f"TMap POI API 오류: {resp.status_code}",
            "detail": resp.text[:500],
            "debug": debug_info,
        }), 200

    data = resp.json()
    pois_wrapper = data.get("searchPoiInfo", {})
    pois = pois_wrapper.get("pois", {}).get("poi", [])

    def safe_float(val, fallback=0):
        """빈 문자열이나 None도 안전하게 처리"""
        if val and str(val).strip():
            try:
                return float(val)
            except (ValueError, TypeError):
                pass
        if fallback and str(fallback).strip():
            try:
                return float(fallback)
            except (ValueError, TypeError):
                pass
        return 0.0

    results = []
    for poi in pois:
        # 좌표: frontLat/Lon → centerLat/Lon → noorLat/Lon 순으로 fallback
        lat = safe_float(poi.get("frontLat"), poi.get("centerLat", poi.get("noorLat", 0)))
        lon = safe_float(poi.get("frontLon"), poi.get("centerLon", poi.get("noorLon", 0)))

        # EV 충전기 정보 파싱
        ev_chargers = []
        ev_data = poi.get("evChargers", {})
        if ev_data:
            charger_list = ev_data.get("evCharger", [])
            if isinstance(charger_list, dict):
                charger_list = [charger_list]
            for ch in charger_list:
                ev_chargers.append({
                    "chargerId": ch.get("chargerId", ""),
                    "stationId": ch.get("stationId", ""),
                    "operatorName": ch.get("operatorName", ""),
                    "powerType": ch.get("powerType", ""),
                    "isFast": ch.get("isFast", ""),
                    "isAvailable": ch.get("isAvailable", ""),
                    "status": ch.get("status", ""),
                    "type": ch.get("type", ""),
                })

        results.append({
            "name": poi.get("name", ""),
            "orgName": poi.get("orgName", ""),
            "address": poi.get("addr", "") or " ".join(filter(None, [
                poi.get("upperAddrName", ""),
                poi.get("middleAddrName", ""),
                poi.get("lowerAddrName", ""),
            ])),
            "roadName": poi.get("roadName", ""),
            "latitude": lat,
            "longitude": lon,
            "radius": poi.get("radius", ""),
            "category": poi.get("classCd", ""),
            "fastChargerTotal": poi.get("fastEvChargerTotalCount", "0"),
            "fastChargerAvailable": poi.get("fastEvChargerAvailableCount", "0"),
            "normalChargerTotal": poi.get("normalEvChargerTotalCount", "0"),
            "normalChargerAvailable": poi.get("normalEvChargerAvailableCount", "0"),
            "evChargers": ev_chargers,
            "tel": poi.get("telNo", ""),
            "visitCount3Month": poi.get("visitCount3Month", ""),
        })

    return jsonify({
        "totalCount": pois_wrapper.get("totalCount", 0),
        "keyword": keyword,
        "radius": radius,
        "results": results,
        "debug": debug_info,
        "rawResponse": data,  # 디버깅용 원본 응답
    })


@app.route("/api/rest-area", methods=["GET"])
def rest_area_list():
    """보조: 한국도로공사 고속도로 휴게소 목록 조회"""
    resp = requests.get(
        "https://data.ex.co.kr/openapi/locationinfo/locationinfoRest",
        params={"key": "6958508075", "type": "json", "numOfRows": "300", "pageNo": "1"},
        timeout=10,
    )
    if resp.status_code != 200:
        return jsonify({"error": "도로공사 API 오류"}), resp.status_code

    data = resp.json()
    return jsonify(data)


if __name__ == "__main__":
    if not TMAP_APP_KEY:
        print("\n⚠️  TMAP_APP_KEY 환경변수를 설정해주세요.")
        print("   TMAP_APP_KEY=your_key python3 app.py\n")
        print("   TMap API 키 발급: https://openapi.sk.com\n")
    else:
        print(f"✅ TMap API Key: {TMAP_APP_KEY[:8]}...")

    print("🚀 http://localhost:5050 에서 데모를 확인하세요.\n")
    app.run(host="0.0.0.0", port=5050, debug=True)
