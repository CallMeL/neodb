from unittest.mock import MagicMock, patch

import pytest
from lxml import html

from catalog.common import ParseError, ResourceContent, SiteManager
from catalog.models import CatalogCollection, ExternalResource, IdType, SiteName
from catalog.sites.douban_collection import DoubanCollection
from journal.models import Collection
from users.models import APIdentity


@pytest.mark.django_db(databases="__all__")
class TestDoubanCollection:
    @pytest.fixture(autouse=True)
    def setup_data(self):
        """Set up test data for all tests"""
        # Create a test user identity
        self.test_identity = APIdentity.objects.create(
            username="test_user", domain="example.com"
        )

    def test_site_registration(self):
        """Test that DoubanCollection is properly registered with SiteManager"""
        site_cls = SiteManager.get_site_cls_by_id_type(IdType.DoubanCollection)
        assert site_cls is DoubanCollection
        assert DoubanCollection.SITE_NAME == SiteName.Douban
        assert DoubanCollection.ID_TYPE == IdType.DoubanCollection
        assert DoubanCollection.DEFAULT_MODEL == CatalogCollection

    def test_url_patterns(self):
        """Test URL pattern matching for Douban collections"""
        valid_urls = [
            "https://www.douban.com/doulist/123456/",
            "http://www.douban.com/doulist/123456",
            "https://m.douban.com/doulist/123456/",
            "http://m.douban.com/doulist/123456",
            "https://www.douban.com/doulist/123456/?start=25",
            "https://m.douban.com/doulist/123456/?start=50",
        ]

        invalid_urls = [
            "https://www.douban.com/group/123456/",
            "https://www.douban.com/people/123456/",
            "https://www.douban.com/note/123456/",
            "https://book.douban.com/subject/123456/",
            "https://www.example.com/doulist/123456/",
        ]

        for url in valid_urls:
            site = SiteManager.get_site_by_url(url)
            assert site is not None
            assert isinstance(site, DoubanCollection)

        for url in invalid_urls:
            site = SiteManager.get_site_by_url(url)
            assert not isinstance(site, DoubanCollection)

    def test_url_id_conversion(self):
        """Test URL to ID and ID to URL conversion"""
        test_id = "123456"
        test_url = f"https://www.douban.com/doulist/{test_id}/"

        # Test id_to_url
        assert DoubanCollection.id_to_url(test_id) == test_url

        # Test url_to_id
        site = SiteManager.get_site_by_url(test_url)
        assert site is not None
        assert site.id_value == test_id
        assert site.url == test_url

    @patch("catalog.sites.douban_collection.DoubanDownloader")
    def test_get_collection_details(self, mock_downloader):
        """Test extracting collection details"""
        # Create mock HTML content
        html_content = """
        <div class="doulist-filter">
            <span>(42)</span>
        </div>
        <h1><span>Test Collection Title</span></h1>
        """
        mock_html = html.fromstring(html_content)

        # Setup mock
        mock_instance = MagicMock()
        mock_downloader.return_value = mock_instance
        mock_instance.download.return_value = mock_instance
        mock_instance.html.return_value = mock_html

        # Test the function
        site = DoubanCollection(url="https://www.douban.com/doulist/123456/")
        details = site.get_collection_details()

        # Verify results
        assert details["title"] == "Test Collection Title"
        assert details["page_count"] == 1  # 42 / 25 = 1.68, which should round to 1

    @patch("catalog.sites.douban_collection.DoubanDownloader")
    def test_get_item_links(self, mock_downloader):
        """Test extracting item links from collection pages"""
        # Create mock HTML content
        html_content = """
        <div class="doulist-item">
            <div class="title"><a href="https://book.douban.com/subject/1234567/">Item 1</a></div>
        </div>
        <div class="doulist-item">
            <div class="title"><a href="https://movie.douban.com/subject/7654321/">Item 2</a></div>
        </div>
        <div class="doulist-item">
            <div class="title"><a href=""></a></div>
        </div>
        """
        mock_html = html.fromstring(html_content)

        # Setup mock
        mock_instance = MagicMock()
        mock_downloader.return_value = mock_instance
        mock_instance.download.return_value = mock_instance
        mock_instance.html.return_value = mock_html

        # Test the function
        site = DoubanCollection(url="https://www.douban.com/doulist/123456/")
        links = site.get_item_links(1)  # Just test one page

        # Verify results
        assert len(links) == 2  # The third item has an empty href and should be skipped
        assert links[0] == "https://book.douban.com/subject/1234567/"
        assert links[1] == "https://movie.douban.com/subject/7654321/"

    @patch("catalog.sites.douban_collection.DoubanCollection.get_collection_details")
    @patch("catalog.sites.douban_collection.DoubanCollection.get_item_links")
    def test_scrape(self, mock_get_item_links, mock_get_collection_details):
        """Test scraping a Douban collection"""
        # Setup mocks
        mock_get_collection_details.return_value = {
            "title": "Test Collection Title",
            "page_count": 2,
        }
        mock_get_item_links.return_value = [
            "https://book.douban.com/subject/1234567/",
            "https://movie.douban.com/subject/7654321/",
        ]

        # Test the scrape function
        site = DoubanCollection(url="https://www.douban.com/doulist/123456/")
        result = site.scrape()

        # Verify results
        assert isinstance(result, ResourceContent)
        assert result.metadata["title"] == "Test Collection Title"
        assert result.metadata["brief"].startswith("Synced from:")
        assert result.metadata["source_url"] == site.url
        assert len(result.metadata["related_resources"]) == 2
        assert (
            result.metadata["related_resources"][0]["url"]
            == "https://book.douban.com/subject/1234567/"
        )

    @patch("catalog.sites.douban_collection.DoubanDownloader")
    def test_get_collection_details_error_handling(self, mock_downloader):
        """Test error handling in get_collection_details"""
        # Setup mock to raise exception
        mock_instance = MagicMock()
        mock_downloader.return_value = mock_instance
        mock_instance.download.return_value = mock_instance
        mock_instance.html.return_value = html.fromstring(
            "<html><body></body></html>"
        )  # No doulist-filter

        # Test the function
        site = DoubanCollection(url="https://www.douban.com/doulist/123456/")
        with pytest.raises(ParseError) as exc_info:
            site.get_collection_details()

        # Verify error message
        assert "doulist-filter elements not found" in str(exc_info.value)

    @patch("catalog.sites.douban_collection.DoubanCollection.get_resource_ready")
    @patch("catalog.sites.douban_collection.SiteManager.get_site_by_url")
    def test_create_collection_from_resource(
        self, mock_get_site_by_url, mock_get_resource_ready
    ):
        """Test creating a journal collection from a Douban collection"""
        # Setup mocks and test data
        catalog_collection = CatalogCollection.objects.create(
            title="Test Collection", brief="Test description"
        )

        # Create external resource
        resource = ExternalResource.objects.create(
            id_type=IdType.DoubanCollection,
            id_value="123456",
            url="https://www.douban.com/doulist/123456/",
            metadata={
                "title": "Test Collection",
                "brief": "Test description",
                "related_resources": [
                    {"url": "https://book.douban.com/subject/1234567/"},
                    {"url": "https://movie.douban.com/subject/7654321/"},
                ],
            },
            item=catalog_collection,
        )

        # Setup mock for get_resource_ready
        mock_get_resource_ready.return_value = resource

        # Setup mock for get_site_by_url to handle item URLs
        def side_effect_get_site_by_url(url):
            mock_site = MagicMock()
            mock_site.get_item.return_value = None

            mock_item_resource = MagicMock()
            mock_item = MagicMock()
            mock_item_resource.item = mock_item
            mock_site.get_resource_ready.return_value = mock_item_resource

            return mock_site

        mock_get_site_by_url.side_effect = side_effect_get_site_by_url

        # Test the function
        site = DoubanCollection(url="https://www.douban.com/doulist/123456/")
        collection, success_count, failed_urls = site.create_collection_from_resource(
            self.test_identity
        )

        # Verify results
        assert isinstance(collection, Collection)
        assert collection.title == "Test Collection"
        assert collection.brief == "Test description"
        assert collection.owner == self.test_identity
        assert collection.visibility == 0  # Public by default
        assert collection.catalog_item == catalog_collection
        assert success_count == 2
        assert len(failed_urls) == 0

    @patch("catalog.sites.douban_collection.DoubanCollection.get_resource_ready")
    @patch("catalog.sites.douban_collection.SiteManager.get_site_by_url")
    def test_create_collection_with_failed_items(
        self, mock_get_site_by_url, mock_get_resource_ready
    ):
        """Test creating a collection with some failed item retrievals"""
        # Setup mocks and test data
        catalog_collection = CatalogCollection.objects.create(
            title="Test Collection", brief="Test description"
        )

        resource = ExternalResource.objects.create(
            id_type=IdType.DoubanCollection,
            id_value="123456",
            url="https://www.douban.com/doulist/123456/",
            metadata={
                "title": "Test Collection",
                "brief": "Test description",
                "related_resources": [
                    {"url": "https://book.douban.com/subject/1234567/"},
                    {"url": "https://invalid.url/"},
                    {"url": "https://movie.douban.com/subject/7654321/"},
                ],
            },
            item=catalog_collection,
        )

        # Setup mock for get_resource_ready
        mock_get_resource_ready.return_value = resource

        # Setup mock for get_site_by_url to handle different URLs
        def side_effect_get_site_by_url(url):
            if url == "https://invalid.url/":
                return None

            mock_site = MagicMock()
            if url == "https://book.douban.com/subject/1234567/":
                mock_site.get_item.return_value = None
                mock_item_resource = MagicMock()
                mock_item = MagicMock()
                mock_item_resource.item = mock_item
                mock_site.get_resource_ready.return_value = mock_item_resource
            else:  # Movie URL - simulate failure to fetch
                mock_site.get_item.return_value = None
                mock_site.get_resource_ready.return_value = None

            return mock_site

        mock_get_site_by_url.side_effect = side_effect_get_site_by_url

        # Test the function
        site = DoubanCollection(url="https://www.douban.com/doulist/123456/")
        collection, success_count, failed_urls = site.create_collection_from_resource(
            self.test_identity
        )

        # Verify results
        assert isinstance(collection, Collection)
        assert success_count == 1  # Only the book item succeeded
        assert len(failed_urls) == 2  # Both the invalid URL and movie URL should fail
        assert "https://invalid.url/" in failed_urls
        assert "https://movie.douban.com/subject/7654321/" in failed_urls
