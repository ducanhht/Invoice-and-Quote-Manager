import pytest


@pytest.fixture
def client(client, db, django_user_model):
    user = django_user_model.objects.create_superuser(username="test-accountant")
    client.force_login(user)
    return client
