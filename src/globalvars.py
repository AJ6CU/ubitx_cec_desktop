import console
import os
import tkinter.font as font
from tkinter import messagebox
import importlib.resources as pkg_resources

# from pygubu.plugins import ptk
import tkinter as tk
import pkgutil
import io


#application required files################################################
#
#   This handles finding an image in both development mode and package mode
#   It always returns an image, either naticce PhotoImage or one that has been
#   preprocessed by Pillow first and then by PhotoImage.
_image_cache = {}
def get_image(filename, master=None):
    # If we already loaded this image, return the cached version
    if filename in _image_cache:
        return _image_cache[filename]

    image = pkgutil.get_data('ubitx_cec_desktop', filename)
    if image is not None:
        photo  = tk.PhotoImage(data=image, master=master)
    else:
        imagepath = os.path.join(os.path.dirname(os.path.realpath(__file__)), filename)
        photo = tk.PhotoImage(file=imagepath, master=master)

    # Store the photo in the cache before returning it
    _image_cache[filename] = photo
    return photo


config = None

APPVERSION = "1.0rc2"
APPDATE = "December 1, 2026"

RADIOTIMEOUT=5          # give the operator 5 seconds to remember to turn on the radio.

MAIN_WINDOW_OFFSET = "+5+30"
POPUP_WINDOW_OFFSET = "+50+50"
VNUMERICKEYBOARD_OFFSET = "+600+160"        #"+550+160"
VALPHAKEYBOARD_OFFSET = "+375+160"

RELOADICON = "reloadicon.png"
UPARROWBUTTONNORMAL = "arrow_up_normal.png"
UPARROWBUTTONPRESSED = "arrow_up_pressed.png"
UPARROWBUTTONDISABLED = "arrow_up_normal_disabled.png"
DOWNARROWBUTTONNORMAL = "arrow_down_normal.png"
DOWNARROWBUTTONPRESSED = "arrow_down_pressed.png"
DOWNARROWBUTTONDISABLED = "arrow_down_normal_disabled.png"

CURSOR = "\u2581"

BAUD = 57600     #9600  Not clear that 9600 is fast enough...

MASTER_CAL_BOUNDS = {'LOW': -500000, 'HIGH': 500000}
BFO_CAL_BOUNDS = {'LOW': 11048000, 'HIGH': 12010000}
CW_CAL_BOUNDS = {'LOW': 11048000, 'HIGH': 12010000}
CW_TONE_BOUNDS = {'LOW':100, 'HIGH': 2000}
CW_SPEED_WPM_BOUNDS = {'LOW':1, 'HIGH': 250}
CW_START_TX_BOUNDS = {'LOW': 0, 'HIGH': 500}
CW_DELAY_Return_RX_BOUNDS = {'LOW': 10, 'HIGH': 2500}   # FIX (2026-12-24): what KD8CEC keeps; see uBITX_Link.CW_LIMITS

FREQ_BOUNDS ={'LOW':0, 'HIGH':60000000}            # Min/Max for valid frequencies.

CW_KeyType = {  # 0: straight, 1 : iambica, 2: iambicb
    "0": "STRAIGHT",
    "1": "IAMBICA",
    "2": "IAMBICB"
}

CW_KeyValue = {
    "STRAIGHT": 0x0,
    "IAMBICA": 0x01,
    "IAMBICB": 0x02
}

CW_Sidetone_Values = ["100","200","250","300","350","400","425","450","475","500","525","550","575","600","625",
                      "650","675","700","725","750","775","800","850","900"]

CW_WPM_Values = ["1","5","8","10","11","12","13","14","15","16","17","18","19","20","21","22","23","24","25","26","27",
                 "28","29","30","31","32","33","34","35","36","37","38","39","40","41","42","43","44","45"]

Start_TX_Values = ["0","10","25","50","75","100", "125", "150", "175", "200", "225","250","300","325","350","375","400",
                   "425","450","475","500"]

Delay_Return_RX_Values = ["0", "100","200","300","400","500","600","700","800","900","1000","1100","1200","1300","1400",
                          "1500", "1600", "1700","1800","1900","2000","2100","2200","2300","2400","2500"]

MCU_Headroom_Values = ["40","50","60","70","80","90","100","110","150","160","170","180","190","200"]

Frequency_To_Run_UX_loop = ["250","300","350","400","425","450","475","500","550","600","650","675","700","725","800"]

MCU_Read_Completion_Wait_Period = ["5", "10", "15", "20", "25", "30", "40", "50","60","70","80","90"]

#
#   Band limits. Probably should be retrieved from eeprom. Perhaps later...
#
bandStart = {"Band160m":1800000,"Band80m":3500000,"Band40m":7000000,"Band30m":10100000,
             "Band20m":14000000, "Band17m":18068000, "Band15m":21000000, "Band12m":24890000,
             "Band10m":28000000}
bandEnd =   {"Band160m":2000000,"Band80m":4000000,"Band40m":7300000,"Band30m":10150000,
             "Band20m":14350000, "Band17m":18168000, "Band15m":21450000, "Band12m":24990000,
             "Band10m":29700000}
# bandSampleSize =   {"Band160m":1660,"Band80m":4160,"Band40m":2500,"Band30m":410,
#              "Band20m":2910, "Band17m":830, "Band15m":3750, "Band12m":830,
#              "Band10m":14160}



#   VFO Formatting Functions
#####################################################################################
### Start VFO Formatting Functions
#   These are methods are used to format the VFO with a delimiter (typically a period)
#   And to offset the VFO if we are in CW mode and the user has selected to see the TX freq
#####################################################################################

def formatVFO(VFO):
    number_delimiter = config.get_NUMBER_DELIMITER()
    reversed_VFO = VFO[::-1]  # Reverse the string
    new_string_parts = []
    for i, char in enumerate(reversed_VFO):
        new_string_parts.append(char)
        # Insert the character after every 'n' characters, except at the very end
        if (i + 1) % 3 == 0 and (i + 1) != len(reversed_VFO):
            new_string_parts.append(number_delimiter)

    return "".join(new_string_parts[::-1])  # Join parts and reverse back

def updateNUMBER_DELIMITER(value):
    config.set_NUMBER_DELIMITER(value)


def formatFrequency(frequency, freqOffset=0):
    temp = str(int(frequency) + freqOffset)
    return formatVFO(temp)


def unformatFrequency(vfo, includeOffset=False, freqOffset=0):
    if includeOffset:
        return (vfo.replace(",", "").replace(".", ""))
    else:
        return (str(int(vfo.replace(",","").replace(".","")) - freqOffset))

# def formatCombobox( combobox, family="Arial", size="36", weight="bold"):
#     # combobox.configure(font=font.Font(family=family, size=size, weight=weight))
#     combobox.configure(font=("Arial",36))


def formatOptionMenu(theWidget, theFont, theWidth):
    theWidget.configure(style="Heading1b.TMenubutton", width=theWidth)
    dropdown_menu = theWidget.nametowidget(theWidget.cget("menu"))
    dropdown_menu.config(font=theFont)




import tkinter as tk

import tkinter as tk


def make_widget_variable(instance, name, widget, var_name_format="{name}_VAR"):
    """Links a Tkinter variable to a widget and assigns it to an instance with a custom variable name."""
    # 1. Create the variable
    var = tk.StringVar(master=widget)

    # 2. Configure the widget to use it
    widget.configure(textvariable=var)

    # 3. Format the dynamic variable name string
    final_var_name = var_name_format.format(name=name)

    # 4. Assign it to the instance
    setattr(instance, final_var_name, var)
    return var


def refresh_menu_by_name(parent, widget_name, new_list, selected_val=None):
    """Updates an OptionMenu dynamically using getattr lookups.

    Looks up the widget via:     getattr(parent, widget_name)
    Looks up the StringVar via:  getattr(parent, widget_name + '_VAR')
    Looks up the callback via:   getattr(parent, widget_name + '_cb')
    """
    var_name = f"{widget_name}_VAR"
    callback_name = f"{widget_name}_CB"

    # 1. Dynamically fetch the Tkinter objects and callback function using string names
    menu_widget = getattr(parent, widget_name, None)
    string_var = getattr(parent, var_name, None)
    callback_func = getattr(parent, callback_name, None)

    # Safety check: Ensure everything required exists on the parent
    if not menu_widget or not string_var or not callback_func:
        console.warn(f"Error: Missing attribute(s) for '{widget_name}' on the parent.")
        return

    # 2. Clear out all the old menu options from the UI display
    menu_widget['menu'].delete(0, 'end')

    # 3. Rebuild the menu choices using the retrieved StringVar and callback
    for choice in new_list:
        menu_widget['menu'].add_command(
            label=choice,
            command=tk._setit(string_var, choice, callback_func)
        )

    # Determine which value to display
    if selected_val in new_list:
        string_var.set(selected_val)  # Set to the requested value
    elif new_list:
        string_var.set(new_list[0])  # Fallback to the first item if choice isn't in list


def validateNumber(value, lowbound, highbound):
    if str(value) == "":
        return False
    elif ((lowbound <= int(value)) & (highbound >= int(value))):
        return True
    else:
        return False

def validateKeyInDict(dict, key, name, parent):
    if key not in dict:
        messagebox.showinfo("Illegal Value for "+ key, "Source value (" + str(key) +") for "+ name+ " is not a valid option\n\nRequested change ignored", parent=parent)
        return False
    else:
        return True

# def trimAndLocateWindow(window,offset):
#     window.update()        # Let things settle down so we can get
#
#     width = window.winfo_width()
#     height = window.winfo_height()
#
#     return(f'{width}x{height}{offset}')
#
#   Shared plotting routines
#
def calculatePlotParameters(canvasWidth, numBars,x_gap, canvasHeight, maxY, y_gap):
    # canvasWidth = current width of canvas where all the bars must fit
    # numBars = total number of bars that need to fit into the canvas
    # x_gap = space on right/left sides between canvas edge and first (last) bar

    x_width = canvasWidth // numBars

    # what is this fixed constant of "8"???
    remainingWidth = canvasWidth - (x_width * numBars) - (2*x_gap)

    x_stretch = remainingWidth / numBars
    y_stretch = (canvasHeight - y_gap)/maxY

    return x_width, x_stretch, y_stretch

def calculatePlotBar(canvasHeight, x, ymag, x_width, x_stretch, x_gap, y_stretch, y_gap):
    # canvasHeight = the height of the canvas in pixels
    # x = number of the bar being plotted
    # ymag = actual magnitude of the bar
    # x_width = width of the bar
    # x_stretch = multiply factor to make total bars just fit on the canvas
    # fixedParms = parameters that are "fixed" regardless of number of bars plotted
    x0 = round((x * x_stretch) + (x * x_width) + x_gap)
    y0 = round(canvasHeight - ((ymag * y_stretch) + y_gap))
    x1 = round((x * x_stretch) + (x * x_width) + x_width + x_gap)
    y1 = round(canvasHeight - y_gap)

    return x0, y0, x1, y1


def roundToNearest(n, base):
    return base * round(n / base)

