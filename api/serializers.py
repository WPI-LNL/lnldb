"""How the API writes officers, office hours, website notices, events, weekly meetings and sitemap entries as JSON."""
from rest_framework import serializers
from drf_spectacular.utils import extend_schema_serializer
from events.models import OfficeHour, Event2019
from accounts.models import Officer
from data.models import ResizedRedirect
from meetings.models import TermMeeting


# A class docstring here shows in the API reference (Swagger), so write one only for the website's developers.


@extend_schema_serializer(
    exclude_fields=['img', 'class_year']
)
class OfficerSerializer(serializers.ModelSerializer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if self.context.get('request', None):
            fields = self.context['request'].query_params.get('options')
            if fields:
                fields = fields.split(',')
                fields.append('title')
                fields.append('name')
                allowed = set(fields)
                current = set(self.fields.keys())
                for field_name in current - allowed:
                    self.fields.pop(field_name)
            else:
                self.fields.pop('img')
                self.fields.pop('class_year')

    class_year = serializers.IntegerField(source='user.class_year')
    img = serializers.SerializerMethodField()
    name = serializers.CharField(source='user.name')

    def get_img(self, obj):
        if obj.img:
            return obj.img.img.url
        else:
            return None

    class Meta:
        model = Officer
        fields = ('title', 'name', 'img', 'class_year')


class HourSerializer(serializers.ModelSerializer):
    officer = serializers.CharField(source='officer.exec_position.title')
    location = serializers.CharField(source='location.name')

    class Meta:
        model = OfficeHour
        fields = ('officer', 'day', 'location', 'hour_start', 'hour_end')


class MeetingSerializer(serializers.ModelSerializer):
    """One of the club's weekly meetings in a term, as the website shows it."""
    name = serializers.CharField(source='meeting_type.public_name')
    day_name = serializers.CharField(source='get_day_display')
    when = serializers.CharField()
    location = serializers.SerializerMethodField()
    building = serializers.SerializerMethodField()
    term = serializers.CharField(source='term.code')
    term_classes_start = serializers.DateField(source='term.classes_start')
    term_classes_end = serializers.DateField(source='term.classes_end')

    class Meta:
        model = TermMeeting
        fields = ('name', 'day', 'day_name', 'start', 'end', 'when', 'location', 'building', 'term',
                  'term_classes_start', 'term_classes_end')

    def get_location(self, row) -> str:
        return row.location.name if row.location_id else None

    def get_building(self, row) -> str:
        return row.location.building.name if row.location_id else None


class NotificationSerializer(serializers.BaseSerializer):
    def to_representation(self, instance):
        ref_id = "LNLWN-" + str(instance.pk)
        class_type = 2
        if instance.target == "all" or instance.target == "All":
            if instance.dismissible is True and instance.format == "alert":
                class_type = 2
            else:
                class_type = 1
        elif instance.dismissible is True:
            class_type = 3
        return {
            'id': ref_id,
            'class': class_type,
            'format': instance.format,
            'type': instance.type,
            'expires': instance.expires,
            'title': instance.title,
            'message': instance.message
        }


class EventSerializer(serializers.ModelSerializer):
    location = serializers.CharField(source='location.name')
    datetime_start = serializers.DateTimeField(format="%Y-%m-%dT%H:%M:%S%z", read_only=True)
    datetime_end = serializers.DateTimeField(format="%Y-%m-%dT%H:%M:%S%z", read_only=True)

    class Meta:
        model = Event2019
        # While time_unknown is true, the start and end are the whole day: show the date and not the times.
        fields = ('id', 'event_name', 'description', 'location', 'datetime_start', 'datetime_end', 'time_unknown')


class RedirectSerializer(serializers.ModelSerializer):
    class Meta:
        model = ResizedRedirect
        fields = ('name', 'old_path')

    def to_representation(self, instance):
        path = instance.old_path
        if instance.old_path[0] == '/':
            path = instance.old_path[1:]
        return {
            'title': instance.name,
            'path': path,
            'category': 'Redirects'
        }
