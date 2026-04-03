import os
import re
import sys
import time
import shutil
import requests
import click
import img2pdf
import configparser
from bs4 import BeautifulSoup
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn
from rich.prompt import Prompt

console = Console()

def load_config():
    config = configparser.ConfigParser()
    config.read('config.ini')
    defaults = {
        'output': '',
        'delay': 0.5,
        'keep_images': False
    }
    if 'SETTINGS' in config:
        settings = config['SETTINGS']
        defaults['output'] = settings.get('output', '')
        defaults['delay'] = settings.getfloat('delay', 0.5)
        defaults['keep_images'] = settings.getboolean('keep_images', False)
    return defaults

def sanitize_filename(name):
    clean = re.sub(r'[\\/*?:"<>|]', "", name).strip()
    return clean.replace('  ', ' ')

def get_session():
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Referer": "https://komiku.org/",
    })
    return session

def extract_chapter_images(url, session):
    try:
        response = session.get(url, timeout=15)
        if response.status_code != 200:
            return None, f"Error {response.status_code}"
        
        soup = BeautifulSoup(response.text, 'html.parser')
        og_title = soup.find('meta', property='og:title')
        if og_title and og_title.get('content'):
            title = og_title['content'].split(' - ')[0].strip()
        else:
            h1_tag = soup.find('h1')
            title = h1_tag.text.strip() if h1_tag else "Unknown Chapter"
        
        reader_area = soup.find('div', id='Baca_Komik') or soup.find('div', class_='isi')
        if not reader_area:
            return None, "Images container not found."
            
        img_tags = reader_area.find_all('img')
        images = [img.get('data-src') or img.get('src') for img in img_tags if img.get('data-src') or img.get('src')]
        images = [i.strip() for i in images if i.strip().startswith('http')]
        
        return {"title": title, "images": images}, None
    except Exception as e:
        return None, str(e)

def extract_series_chapters(url, session):
    try:
        response = session.get(url, timeout=15)
        if response.status_code != 200:
            return None, f"Error {response.status_code}"
        
        soup = BeautifulSoup(response.text, 'html.parser')
        og_title = soup.find('meta', property='og:title')
        if og_title and og_title.get('content'):
            series_title = og_title['content'].split(' - ')[0].replace('Komik ', '').strip()
        else:
            h1_tag = soup.find('h1')
            series_title = h1_tag.text.replace('Komik ', '').strip() if h1_tag else "Unknown Series"
        
        chapter_list = []
        all_links = soup.find_all('a', href=True)
        for link in all_links:
            href = link['href']
            text = link.text.strip()
            if '-chapter-' in href and ('chapter' in text.lower() or 'ch.' in text.lower()):
                if not any(c['url'] == href for c in chapter_list):
                    if href.startswith('https://komiku.org/'):
                        chapter_list.insert(0, {"title": text, "url": href})
        
        return {"title": series_title, "chapters": chapter_list}, None
    except Exception as e:
        return None, str(e)

def download_chapter(url, session, output_base_dir, progress, delay=0.5, keep_images=False):
    data, error = extract_chapter_images(url, session)
    if error:
        console.print(f"[red]Error:[/red] {error}")
        return False
        
    title = data["title"]
    images = data["images"]
    if not images:
        return False
        
    sanitized_title = sanitize_filename(title)
    temp_dir = f".tmp_{os.urandom(4).hex()}"
    os.makedirs(temp_dir, exist_ok=True)
        
    dl_task = progress.add_task(f"[dim]{title}[/dim]", total=len(images))
    
    local_paths = []
    for i, img_url in enumerate(images):
        ext = img_url.split('.')[-1].split('?')[0].lower()
        if ext not in ['jpg', 'jpeg', 'png', 'webp']: ext = "jpg"
        
        filepath = os.path.join(temp_dir, f"{i+1:03d}.{ext}")
        
        for attempt in range(3):
            try:
                img_resp = session.get(img_url, timeout=15)
                if img_resp.status_code == 200:
                    with open(filepath, 'wb') as f:
                        f.write(img_resp.content)
                    local_paths.append(filepath)
                    time.sleep(delay)
                    break
            except:
                time.sleep(1)
        
        progress.advance(dl_task)
    
    pdf_filename = f"{sanitized_title}.pdf"
    pdf_path = os.path.join(output_base_dir, pdf_filename)
    
    try:
        with open(pdf_path, "wb") as f:
            f.write(img2pdf.convert(local_paths))
        console.print(f"[dim]PDF Saved:[/dim]     [bold green]Success[/bold green] -> [white]{pdf_filename}[/white]")
        
        if keep_images:
            perm_dir = os.path.join(output_base_dir, sanitized_title)
            if os.path.exists(perm_dir): shutil.rmtree(perm_dir)
            shutil.move(temp_dir, perm_dir)
        else:
            shutil.rmtree(temp_dir)
            
    except Exception as e:
        console.print(f"[red]PDF Error:[/red] {str(e)}")
            
    progress.remove_task(dl_task)
    return True

@click.command()
@click.argument('url', required=False)
@click.option('--output', '-o', help='Output directory')
@click.option('--all', 'download_all_flag', is_flag=True, help='Download all chapters')
@click.option('--keep-images', is_flag=True, help='Keep raw images')
def main(url, output, download_all_flag, keep_images):
    config = load_config()
    final_output = output or config['output'] or "."
    final_keep = keep_images or config['keep_images']
    final_delay = config['delay']

    console.print(f"\n[bold green]komikudl-py[/bold green] | [dim]Simple Komiku Downloader[/dim]\n", justify="center")
    
    if not url:
        url = Prompt.ask("[bold cyan]Input Komiku URL[/bold cyan]")
    
    if "komiku.id" in url:
        url = url.replace("komiku.id", "komiku.org")
    
    session = get_session()
    if not os.path.exists(final_output):
        os.makedirs(final_output, exist_ok=True)

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        console=console
    ) as progress:
        
        if "/manga/" in url:
            scan_task = progress.add_task("[cyan]Searching for chapters...", total=None)
            series_data, error = extract_series_chapters(url, session)
            progress.remove_task(scan_task)
            
            if error:
                console.print(f"[red]Error:[/red] {error}")
                sys.exit(1)
            
            chapters = series_data["chapters"]
            series_title = series_data["title"]
            
            console.print(f"[dim]Title:[/dim]          [bold white]{series_title}[/bold white]")
            console.print(f"[dim]Total Chapters:[/dim] [bold yellow]{len(chapters)}[/bold yellow]\n")
            
            if download_all_flag:
                to_download = chapters
            else:
                mode_choice = Prompt.ask(
                    "\n[bold cyan]Download Mode[/bold cyan]",
                    choices=["1", "2"],
                    default="1"
                )
                
                if mode_choice == "1":
                    last_chapters = chapters[-10:]
                    console.print("\n[bold yellow]Latest Chapters:[/bold yellow]")
                    for idx, ch in enumerate(last_chapters):
                        console.print(f"  [cyan][{idx+1:02d}][/cyan] {ch['title']}")
                    
                    ch_choice = Prompt.ask(
                        f"\n[bold cyan]Select Index (1-{len(last_chapters)})[/bold cyan]",
                        default=str(len(last_chapters))
                    )
                    try:
                        selected_idx = int(ch_choice) - 1
                        to_download = [last_chapters[selected_idx]]
                    except:
                        to_download = [chapters[-1]]
                else:
                    to_download = chapters
            
            series_dir = os.path.join(final_output, sanitize_filename(series_title))
            os.makedirs(series_dir, exist_ok=True)

            for chapter in to_download:
                download_chapter(chapter['url'], session, series_dir, progress, delay=final_delay, keep_images=final_keep)
                
            console.print(f"\n[bold green]Success![/bold green] All chapters saved: [white]{series_dir}[/white]\n")
        else:
            scan_task = progress.add_task("[cyan]Loading chapter info...", total=None)
            success = download_chapter(url, session, final_output, progress, delay=final_delay, keep_images=final_keep)
            progress.remove_task(scan_task)
            
            if success:
                console.print(f"\n[bold green]Success![/bold green] Download complete.\n")
            else:
                sys.exit(1)

if __name__ == "__main__":
    main()