from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.http import QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.decorators import method_decorator
from django.utils.translation import gettext_lazy as _
from geopy.distance import geodesic
from rest_framework import status
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from base.models import Company
from geofencing.forms import GeoFencingSetupForm

from .models import GeoFencing
from .serializers import *


class GeoFencingSetupGetPostAPIView(APIView):
    permission_classes = [IsAuthenticated]

    @method_decorator(
        permission_required("geofencing.view_geofencing", raise_exception=True),
        name="dispatch",
    )
    def get(self, request):
        print("GET REQUEST → Fetching GeoFencing for user")

        company = request.user.employee_get.get_company()
        print("User Company 32=", company)

        location = get_object_or_404(GeoFencing, company_id=company.id)
        print("Fetched Location 36=", location)
        serializer = GeoFencingSetupSerializer(location)
        print("Fetched serializer 37=", serializer)

        print("GET RESPONSE →", serializer.data)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @method_decorator(
        permission_required("geofencing.add_geofencing", raise_exception=True),
        name="dispatch",
    )
    def post(self, request):
        print("POST REQUEST RECEIVED =", request.data)

        data = request.data

        # Convert QueryDict to normal dict
        if isinstance(data, QueryDict):
            data = data.dict()

        # Attach company id for normal users
        if not request.user.is_superuser:
            company = request.user.employee_get.get_company()
            if company:
                data["company"] = company.id
                print("⚡ Company assigned correctly:", data["company"])


            if company:
                data["company_id"] = company.id
                print("Company ID added into data:", data)

        # Extract lat/lng
        lat = data.get("latitude")
        lng = data.get("longitude")

        print("Received LAT:", lat)
        print("Received LNG:", lng)

        # --------------------------------------------
        # 🔥 GOOGLE MAP API ADDRESS VALIDATION ADDED
        # --------------------------------------------
        if lat and lng:
            if settings.GOOGLE_MAPS_API_KEY:
                try:
                    url = (
                        f"https://maps.googleapis.com/maps/api/geocode/json?"
                        f"latlng={lat},{lng}&key={settings.GOOGLE_MAPS_API_KEY}"
                    )

                    print("GOOGLE API URL:", url)

                    response = requests.get(url, timeout=10)
                    geo_data = response.json()

                    print("GOOGLE GEO DATA =", geo_data)

                    if geo_data.get("status") != "OK":
                        print("GOOGLE API ERROR STATUS →", geo_data.get("status"))
                        return Response(
                            {"error": "Invalid coordinates or Google API error."},
                            status=status.HTTP_400_BAD_REQUEST,
                        )

                    formatted_address = geo_data["results"][0].get("formatted_address")
                    data["address"] = formatted_address

                    print("Formatted Address Saved:", formatted_address)

                except Exception as e:
                    print("GOOGLE API FAILED →", str(e))
                    return Response(
                        {"error": f"Google API request failed: {str(e)}"},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )
        else:
            print("LAT or LNG missing → skipping address validation")

        # --------------------------------------------
        # SAVE INTO DATABASE
        # --------------------------------------------
        print("FINAL DATA BEFORE SAVE =", data)

        serializer = GeoFencingSetupSerializer(data=data)

        if serializer.is_valid():
            serializer.save()
            print("SAVED SUCCESSFULLY =", serializer.data)
            return Response(serializer.data, status=status.HTTP_201_CREATED)

        print("VALIDATION ERRORS →", serializer.errors)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class GeoFencingSetupPutDeleteAPIView(APIView):
    permission_classes = [IsAuthenticated]

    @method_decorator(
        permission_required("geofencing.change_geofencing", raise_exception=True),
        name="dispatch",
    )
    def put(self, request, pk):
        location = get_object_or_404(GeoFencing, pk=pk)
        company = request.user.employee_get.get_company()
        if request.user.is_superuser or company == location.company_id:
            serializer = GeoFencingSetupSerializer(
                location, data=request.data, partial=True
            )
            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data, status=status.HTTP_200_OK)
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        raise serializers.ValidationError("Access Denied..")

    @method_decorator(
        permission_required("geofencing.delete_geofencing", raise_exception=True),
        name="dispatch",
    )
    def delete(self, request, pk):
        location = get_object_or_404(GeoFencing, pk=pk)
        company = request.user.employee_get.get_company()
        if request.user.is_superuser or company == location.company_id:
            location.delete()
            return Response(
                {"message": "GeoFencing location deleted successfully"},
                status=status.HTTP_200_OK,
            )
        raise serializers.ValidationError("Access Denied..")


class GeoFencingEmployeeLocationCheckAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get_company(self, request):
        try:
            company = request.user.employee_get.get_company()
            print("🔥 Company Found:", company)
            return company
        except Exception as e:
            print("❌ Error finding company:", e)
            raise serializers.ValidationError(e)

    def get_company_location(self, request):
        company = self.get_company(request)
        try:
            location = GeoFencing.objects.get(company_id=company)

            print("🏢 GeoFencing Data Received:")
            for field, value in location.__dict__.items():
                print(f"   {field} = {value}")

            return location

        except Exception as e:
            print("❌ Error getting geofencing location:", e)
            raise serializers.ValidationError(e)

    def post(self, request):
        print("\n====================")
        print("📡 API HIT! (POST /location-check)")
        print("====================")

        print("📌 Incoming Request Data:", request.data)

        serializer = EmployeeLocationSerializer(data=request.data)
        company_location = self.get_company_location(request)

        # Debug for geofence start
        print("▶ Geofence Start Status =", company_location.start)

        if company_location.start:
            if serializer.is_valid():
                geofence_center = (
                    company_location.latitude,
                    company_location.longitude,
                )
                employee_location = (
                    request.data.get("latitude"),
                    request.data.get("longitude"),
                )

                print("📍 Geofence Center =", geofence_center)
                print("🧍 Employee Location =", employee_location)

                distance = geodesic(geofence_center, employee_location).meters

                print("📏 Distance =", distance, "meters")
                print("🎯 Allowed Radius =", company_location.radius_in_meters)

                if distance <= company_location.radius_in_meters:
                    print("✅ Employee is INSIDE the geofence")
                    return Response(
                        {"message": "Inside the geofence"},
                        status=status.HTTP_200_OK,
                    )

                print("❌ Employee is OUTSIDE the geofence")
                return Response(
                    {"message": "Outside the geofence"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            print("❌ Serializer Errors:", serializer.errors)
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        print("⛔ Geofencing is not started for this company")
        raise serializers.ValidationError("Geofencing is not yet started..")


class GeoFencingSetUpPermissionCheck(APIView):
    permission_classes = [IsAuthenticated]

    @method_decorator(
        permission_required("geofencing.view_geofencing", raise_exception=True),
        name="dispatch",
    )
    def get(self, request):
        return Response(status=200)


def get_company(request):
    try:
        selected_company = request.session.get("selected_company")
        if selected_company == "all":
            return None
        company = Company.objects.get(id=selected_company)
        return company
    except Exception as e:
        raise serializers.ValidationError(e)


def get_company_location(request):
    company = get_company(request)
    try:
        location = GeoFencing.objects.get(company_id=company)
        return location
    except Exception as e:
        raise serializers.ValidationError(e)


@login_required
@permission_required("geofencing.add_localbackup")
def geo_location_config(request):
    if request.method == "POST":
        try:
            form = GeoFencingSetupForm(
                request.POST, instance=get_company_location(request)
            )
        except Exception as e:
            data = request.POST
            if isinstance(data, QueryDict):
                data = data.dict()
            if get_company(request) == None:
                data["company_id"] = None
            form = GeoFencingSetupForm(data=data)
        if form.is_valid():
            form.save()
            messages.success(request, _("Geofencing config created successfully."))
        else:
            messages.info(request, "Not valid")

    try:
        form = GeoFencingSetupForm(instance=get_company_location(request))
    except Exception as e:
        form = GeoFencingSetupForm()
    return render(request, "geo_config.html", {"form": form})
