"""Charts on the survey dashboard: each line is one question, and each point one finished event's average answer, over the
last year, on the 0 (worst) to 4 (best) scale."""
from jchart import Chart
from jchart.config import Axes, DataSet

from events.models import SurveyQuestion

#: The lines' colours, in the questions' order.
COLOURS = ((78, 121, 167), (242, 142, 43), (89, 161, 79), (225, 87, 89), (176, 122, 161), (118, 183, 178))


class SurveyChart(Chart):
    """The questions behind one of the dashboard's four scores."""
    chart_type = 'line'
    scales = {
        'xAxes': [Axes(type='time', position='bottom')],
        'yAxes': [Axes(ticks={'min': 0, 'max': 4})],
    }

    def __init__(self, area, events, ratings):
        """``events`` are the year's events with answers and ``ratings`` is ``events.surveys.ratings`` for them."""
        super().__init__()
        self.area, self.events, self.ratings = area, events, ratings

    def get_datasets(self, *args, **kwargs):
        from events.surveys import average

        lines = []
        asked = [question for question in SurveyQuestion.objects.filter(area=self.area) if question.is_rating]
        for index, question in enumerate(asked):
            points = [{'x': event.datetime_start.isoformat(), 'y': average(self.ratings[event.pk][question])}
                      for event in self.events if self.ratings.get(event.pk, {}).get(question)]
            if points or question.active:
                lines.append(DataSet(label=question.short_label, data=points, type='line', fill=False, lineTension=0,
                                     color=COLOURS[index % len(COLOURS)]))
        return lines
