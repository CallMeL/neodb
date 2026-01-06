from django.db import transaction
from loguru import logger

from catalog.common import *
from catalog.models import *
from journal.models import Collection
from users.models import APIdentity

from .douban import DoubanDownloader


@SiteManager.register
class DoubanCollection(AbstractSite):
    SITE_NAME = SiteName.Douban
    ID_TYPE = IdType.DoubanCollection
    URL_PATTERNS = [
        r"\w+://www\.douban\.com/doulist/(\d+)/{0,1}(?:\?.*)?$",
        r"\w+://m\.douban\.com/doulist/(\d+)/{0,1}(?:\?.*)?$",
    ]
    WIKI_PROPERTY_ID = "?"
    DEFAULT_MODEL = CatalogCollection

    @classmethod
    def id_to_url(cls, id_value):
        return "https://www.douban.com/doulist/" + id_value + "/"

    def get_collection_details(self):
        content = DoubanDownloader(self.url).download().html()

        try:
            ls = content.xpath("//div[@class='doulist-filter']")

            if not ls:
                raise ParseError(self, "doulist-filter elements not found")

            # Page size
            elem = self.query_list(content, ".//span/text()")
            str_text = elem[0]
            num = str_text[1:-1]
            size = int(num) // 25

            # Title
            title = self.query_list(content, "//h1/span/text()")[0]

            return {"title": title, "page_count": size}
        except Exception as e:
            raise ParseError(self, f"Error parsing collection details: {str(e)}")

    def get_item_links(self, pages):
        links = []
        if pages == 0:
            content = DoubanDownloader(self.url).download().html()
            items = self.query_list(
                content, ".//div[@class='doulist-item']//div[@class='title']/a/@href"
            )
            for href in items:
                if not href:
                    continue
                links.append(href)
            return links

        for page in range(pages):
            page_url = f"{self.url}?start={page * 25}"
            content = DoubanDownloader(page_url).download().html()

            items = self.query_list(
                content, ".//div[@class='doulist-item']//div[@class='title']/a/@href"
            )
            for href in items:
                if not href:
                    continue
                links.append(href)
        return links

    def scrape(self):
        try:
            details = self.get_collection_details()
            title = details["title"]
            page_count = details["page_count"]

            item_links = self.get_item_links(page_count)

            data = {
                "title": title,
                "brief": f"Synced from:{self.url}",
                "source_url": self.url,
                "related_resources": [{"url": url} for url in item_links],
            }

            return ResourceContent(metadata=data)
        except Exception as e:
            raise ParseError(self, f"Error scraping collection: {str(e)}")

    def create_collection_from_resource(self, owner_identity: APIdentity, visibility=0):
        """
        Create a collection in the journal app from this Douban collection
        and add all items found in the Douban collection to it

        Args:
            owner_identity (APIdentity): The user who will own the collection
            visibility (int, optional): Collection visibility. Defaults to 0 (public).
                                       0=public, 1=followers, 2=private

        Returns:
            tuple[Collection, int, list[str]]: The created collection, count of successfully added items,
                                               and list of failed URLs
        """
        resource = self.get_resource_ready(
            auto_save=True, auto_create=True, auto_link=False
        )

        if not resource or not resource.item:
            raise ParseError(self, "Failed to create resource for collection")

        catalog_collection = resource.item

        if not isinstance(catalog_collection, CatalogCollection):
            raise ParseError(self, "Resource is not a collection")

        # Transaction to ensure data consistency when creating collection and adding items
        with transaction.atomic():
            # Create the journal collection
            collection = Collection.objects.create(
                owner=owner_identity,
                title=catalog_collection.title,
                brief=catalog_collection.brief,
                visibility=visibility,
                catalog_item=catalog_collection,
            )

            # Get related resources (item URLs) from the resource
            item_urls = []
            if resource.related_resources:
                for related in resource.related_resources:
                    if "url" in related:
                        item_urls.append(related["url"])

            success_count = 0
            failed_urls = []

            # Process each URL
            for url in item_urls:
                try:
                    # Get site handler for URL
                    site = SiteManager.get_site_by_url(url)
                    if not site:
                        logger.warning(f"URL not supported: {url}")
                        failed_urls.append(url)
                        continue

                    # Check if item exists
                    item = site.get_item()

                    # If not, fetch and create it
                    if not item:
                        item_resource = site.get_resource_ready(
                            auto_save=True,
                            auto_create=True,
                            auto_link=False,  # Set to False for faster processing
                        )
                        if item_resource:
                            item = item_resource.item

                    # Add to collection
                    if item:
                        collection.append_item(item, note="")
                        success_count += 1
                    else:
                        logger.error(f"Failed to fetch item: {url}")
                        failed_urls.append(url)

                except Exception as e:
                    logger.error(f"Error processing {url}: {e}")
                    failed_urls.append(url)

        # Return the collection and stats
        return collection, success_count, failed_urls
